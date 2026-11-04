"""Private new-run metadata. No SQL transaction spans external execution or I/O."""
from contextlib import contextmanager, closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from .config import DeliveryError
from .contracts import normalize_state

SCHEMA = 1
DDL = '''
CREATE TABLE runs (
 run_id TEXT PRIMARY KEY, revision INTEGER NOT NULL CHECK(revision>=0),
 state TEXT NOT NULL CHECK(json_valid(state)), available INTEGER NOT NULL DEFAULT 1 CHECK(available IN (0,1)));
CREATE TABLE config_snapshots (
 run_id TEXT NOT NULL REFERENCES runs(run_id), digest TEXT NOT NULL,
 payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(run_id,digest));
CREATE TABLE attempts (
 run_id TEXT NOT NULL REFERENCES runs(run_id), attempt_id TEXT NOT NULL,
 reservation TEXT NOT NULL CHECK(json_valid(reservation) AND json_extract(reservation,'$.seconds')>=0),
 status TEXT NOT NULL CHECK(status IN ('reserved','uncertain','published')),
 outcome TEXT CHECK(outcome IS NULL OR json_valid(outcome)),
 receipt TEXT CHECK(receipt IS NULL OR json_valid(receipt)),
 PRIMARY KEY(run_id,attempt_id));
CREATE TABLE outcomes (
 run_id TEXT NOT NULL REFERENCES runs(run_id), generation TEXT NOT NULL,
 payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(run_id,generation));
CREATE TABLE review_bindings (
 run_id TEXT NOT NULL REFERENCES runs(run_id), kind TEXT NOT NULL,
 snapshot TEXT NOT NULL, PRIMARY KEY(run_id,kind));
CREATE TABLE deletion_intents (
 run_id TEXT PRIMARY KEY REFERENCES runs(run_id),
 payload TEXT NOT NULL CHECK(json_valid(payload)),
 status TEXT NOT NULL CHECK(status IN ('pending','complete')));
'''


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def local_filesystem(path):
    """Linux mount type allowlist; this is not a hardware durability proof."""
    target = Path(path).resolve()
    mounts = []
    try:
        for line in Path('/proc/self/mountinfo').read_text().splitlines():
            fields = line.split()
            mount = Path(fields[4].replace('\\040', ' ').replace('\\134', '\\'))
            if target.is_relative_to(mount):
                mounts.append((len(mount.parts), fields[fields.index('-') + 1]))
    except (OSError, ValueError) as exc:
        raise DeliveryError('STORAGE_UNSUPPORTED: local filesystem not established', 5) from exc
    if not mounts or max(mounts)[1] not in {'ext2','ext3','ext4','xfs','btrfs','f2fs','zfs','tmpfs','overlay'}:
        raise DeliveryError('STORAGE_UNSUPPORTED: reliable local filesystem required', 5)


class SQLiteStore:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / 'state.sqlite3'

    @contextmanager
    def connection(self, write=False):
        local_filesystem(self.root)
        db = None
        try:
            db = sqlite3.connect(self.path.as_uri() + '?mode=' + ('rw' if write else 'ro'), uri=True, timeout=1)
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA synchronous=FULL')
            if db.execute('PRAGMA journal_mode').fetchone()[0] != 'delete':
                raise DeliveryError('STORAGE_UNSUPPORTED: rollback journal required', 5)
            if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
                raise DeliveryError('STORAGE_SCHEMA_UNSUPPORTED: no reset or migration', 5)
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
        except (sqlite3.Error, OSError) as exc:
            raise DeliveryError('STORAGE_FAILED: SQLite unavailable; preserve metadata and reconcile offline', 5) from exc
        finally:
            if db is not None:
                db.close()  # Rolls back any uncommitted changes, including injected failures.

    def initialize(self):
        local_filesystem(self.root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            with self.connection():
                return
        else:
            os.close(fd)
        try:
            with closing(sqlite3.connect(self.path)) as db:
                db.execute('PRAGMA journal_mode=DELETE')
                db.execute('PRAGMA synchronous=FULL')
                db.executescript('BEGIN IMMEDIATE;\n' + DDL + f'PRAGMA user_version={SCHEMA};\nCOMMIT;')
            sync_directory(self.root)
        except (sqlite3.Error, OSError) as exc:
            raise DeliveryError('STORAGE_FAILED: initialization incomplete; no automatic reset', 5) from exc

    def load(self, run_id):
        with self.connection() as db:
            row = db.execute('SELECT state,revision,available FROM runs WHERE run_id=?', (run_id,)).fetchone()
        if row is None or not row[2]:
            raise DeliveryError('STORAGE_UNAVAILABLE: run missing or marked unavailable; no JSON fallback', 5)
        return normalize_state(json.loads(row[0])), row[1]

    def create(self, state):
        with self.connection(True) as db:
            db.execute('INSERT INTO runs(run_id,revision,state) VALUES (?,0,?)',
                       (state['run_id'], encoded(normalize_state(state))))
            self.config_snapshot(db, state)
        return 0

    @staticmethod
    def config_snapshot(db, state):
        payload = encoded(state.get('config', {}))
        db.execute('INSERT OR IGNORE INTO config_snapshots VALUES (?,?,?)',
                   (state['run_id'], hashlib.sha256(payload.encode()).hexdigest(), payload))

    def update(self, state, revision, reservations=(), publications=(), outcome=None):
        value = normalize_state(state)
        run_id = value['run_id']
        with self.connection(True) as db:
            old = db.execute('SELECT state FROM runs WHERE run_id=? AND revision=? AND available=1',
                             (run_id, revision)).fetchone()
            if old is None:
                raise DeliveryError('STORAGE_STALE_REVISION: reload required', 5)
            previous = json.loads(old[0])
            # Configuration adoption cannot rewind runtime consumption.
            for name, count in previous.get('counters', {}).items():
                if value.get('counters', {}).get(name, 0) < count:
                    raise DeliveryError('STORAGE_BUDGET_REWIND: counters cannot decrease', 5)
            for name in ('seconds', 'known_cost'):
                if value.get(name, 0) < previous.get(name, 0):
                    raise DeliveryError('STORAGE_BUDGET_REWIND: consumption cannot decrease', 5)
            self.config_snapshot(db, value)
            for attempt_id, reservation in reservations:
                db.execute('INSERT INTO attempts VALUES (?,?,?,\'reserved\',NULL,NULL)',
                           (run_id, attempt_id, encoded(reservation)))
            for attempt_id, execution, receipt in publications:
                row = db.execute('SELECT status,outcome,receipt FROM attempts WHERE run_id=? AND attempt_id=?',
                                 (run_id, attempt_id)).fetchone()
                if row is None:
                    raise DeliveryError('STORAGE_ATTEMPT_UNKNOWN: reservation required', 5)
                payload, proof = encoded(execution), encoded(receipt) if receipt is not None else None
                if row[0] == 'published' and row[1:] != (payload, proof):
                    raise DeliveryError('STORAGE_PUBLICATION_CONFLICT: immutable attempt', 5)
                db.execute("UPDATE attempts SET status='published',outcome=?,receipt=? WHERE run_id=? AND attempt_id=?",
                           (payload, proof, run_id, attempt_id))
            if outcome:
                db.execute('INSERT INTO outcomes VALUES (?,?,?)', (run_id, outcome['generation'], encoded(outcome)))
            for kind in ('review_snapshot', 'final_snapshot'):
                db.execute('DELETE FROM review_bindings WHERE run_id=? AND kind=?', (run_id, kind))
                if value.get(kind):
                    db.execute('INSERT INTO review_bindings VALUES (?,?,?)', (run_id, kind, value[kind]))
            db.execute('UPDATE runs SET state=?,revision=revision+1 WHERE run_id=?', (encoded(value), run_id))
        return revision + 1

    def attempts(self, run_id):
        with self.connection() as db:
            return [{'attempt_id': a, 'reservation': json.loads(r), 'status': s,
                     'outcome': json.loads(o) if o else None, 'receipt': json.loads(p) if p else None}
                    for a,r,s,o,p in db.execute('SELECT attempt_id,reservation,status,outcome,receipt FROM attempts WHERE run_id=?', (run_id,))]

    def reconcile(self, state, revision):
        """Charge all uncertain wall reservations once, never silently refund calls/cost."""
        import copy
        value = copy.deepcopy(state)
        with self.connection(True) as db:
            row = db.execute('SELECT revision FROM runs WHERE run_id=?', (state['run_id'],)).fetchone()
            if row is None or row[0] != revision:
                raise DeliveryError('STORAGE_STALE_REVISION: reload required', 5)
            unfinished = db.execute("SELECT attempt_id,reservation FROM attempts WHERE run_id=? AND status='reserved'",
                                    (state['run_id'],)).fetchall()
            if not unfinished:
                return value, revision
            value['seconds'] += sum(json.loads(r).get('seconds', 0) for _,r in unfinished)
            value['reserved_seconds'] = 0
            value['storage_recovery'] = {'uncertain_attempts': [a for a,_ in unfinished], 'protected': True}
            db.execute("UPDATE attempts SET status='uncertain' WHERE run_id=? AND status='reserved'", (state['run_id'],))
            db.execute('UPDATE runs SET state=?,revision=revision+1 WHERE run_id=?', (encoded(value), state['run_id']))
        return value, revision + 1

    def backup(self, destination):
        """Caller holds RepoLock; destination must not replace existing files."""
        destination = Path(destination)
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with self.connection() as source:
            with closing(sqlite3.connect(destination)) as target:
                source.backup(target)
        with destination.open('rb') as stream:
            os.fsync(stream.fileno())
        sync_directory(destination.parent)
