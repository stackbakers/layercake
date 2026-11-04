"""Repository lock, process identity, snapshots and durable run artifacts."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import time
from .config import DeliveryError, atomic_json, read_json, within
from .contracts import normalize_state

EXCLUDED = {'.git', '.local', 'node_modules', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'}


def identity(pid):
    try:
        data = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return None if data[0] == 'Z' else data[19]
    except (OSError, IndexError):
        return None


def alive(owner):
    return bool(owner and identity(owner['pid']) == owner.get('start') and owner.get('start'))


class RepoLock:
    """Stable inode flock: stale metadata is diagnostic, never an unlock signal."""
    def __init__(self, repo, run_id, read_only=False):
        self.repo, self.run_id = repo, run_id
        self.read_only = read_only
        self.stream = None

    def __enter__(self):
        if not self.read_only:
            self.repo.data.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.stream = open(self.repo.data / 'lock', 'r' if self.read_only else 'a+')
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.stream.close()
            raise DeliveryError('BLOCKED: ein Runner besitzt den Repository-Lock', 5) from exc
        try:
            if (self.repo.data / 'state.sqlite3').exists():
                journal = self.repo.data / 'state.sqlite3-journal'
                if self.read_only:
                    # Preview must report recovery before any SQLite read (also
                    # the previous-owner probe), without rolling back a journal.
                    if journal.exists() and journal.stat().st_size:
                        return self
                else:
                    # Only after flock: ordinary SQLite rollback must precede
                    # backend/owner probes and deletion-intent reconciliation.
                    from .sqlite_store import SQLiteStore
                    with SQLiteStore(self.repo.data).connection(True):
                        pass
        except BaseException:
            self.__exit__(None, None, None)
            raise
        self.stream.seek(0)
        old = self.stream.read()
        if old:
            previous = json.loads(old)
            run = self.repo.data / 'runs' / previous['run_id']
            if run.exists():
                try:
                    unavailable = False
                    if (self.repo.data / 'state.sqlite3').exists():
                        from .sqlite_store import SQLiteStore
                        with SQLiteStore(self.repo.data).connection() as db:
                            row = db.execute('SELECT available FROM runs WHERE run_id=?', (previous['run_id'],)).fetchone()
                            unavailable = row is not None and not row[0]
                    child = None if unavailable else Journal(self.repo, previous['run_id']).load().get('active_process')
                except BaseException:
                    self.__exit__(None, None, None)
                    raise
                if alive(child):
                    self.__exit__(None, None, None)
                    raise DeliveryError('BLOCKED: verwaister Agent läuft noch; gezielt cancel ausführen', 5)
        if self.read_only:
            return self
        self.stream.seek(0)
        self.stream.truncate()
        json.dump({'pid': os.getpid(), 'start': identity(os.getpid()), 'run_id': self.run_id}, self.stream)
        self.stream.flush()
        return self

    def __exit__(self, *args):
        if self.stream and not self.stream.closed:
            fcntl.flock(self.stream, fcntl.LOCK_UN)
            self.stream.close()


def files(root):
    p = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=root, capture_output=True, check=True)
    result = {}
    for raw in sorted(set(p.stdout.split(b'\0')) - {b''}):
        name = os.fsdecode(raw)
        if name == '.agent-delivery/config.local.json' or EXCLUDED.intersection(Path(name).parts):
            continue
        path = root / name
        if path.is_symlink():
            # Bindings and imports must not follow a symlink out of the checkout.
            within(root, name)
            result[name] = {'kind': 'symlink', 'value': os.readlink(path)}
        elif path.is_file():
            result[name] = {'kind': 'file', 'hash': hashlib.sha256(path.read_bytes()).hexdigest(), 'mode': stat.S_IMODE(path.stat().st_mode)}
        elif path.exists():
            raise DeliveryError('Submodule/Spezialdatei im Snapshot nicht unterstützt: ' + name)
    return result


def digest(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def snapshot(root):
    return digest(files(root))


class Journal:
    def __init__(self, repo, run_id):
        if not run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in run_id):
            raise DeliveryError('Ungültige Run-ID')
        self.path = repo.data / 'runs' / run_id
        self.state_path = self.path / 'state.json'
        self.repo = repo
        self.marker = self.path / 'backend.json'
        self.backend = 'json'
        self.revision = None
        self.pending = []
        self.pending_outcome = None
        if self.marker.exists():
            if read_json(self.marker) != {'backend': 'sqlite', 'schema_version': 1, 'run_id': run_id}:
                raise DeliveryError('STORAGE_MARKER_INVALID: no fallback', 5)
            self.backend = 'sqlite'
        else:
            if self.state_path.exists():
                if read_json(self.state_path).get('state_backend') == 'sqlite':
                    raise DeliveryError('STORAGE_MARKER_MISSING: no fallback', 5)
            if (repo.data/'state.sqlite3').exists():
                # Check database authority even if an unmarked JSON export exists.
                from .sqlite_store import SQLiteStore
                with SQLiteStore(repo.data).connection() as db:
                    if db.execute('SELECT 1 FROM runs WHERE run_id=?', (run_id,)).fetchone():
                        raise DeliveryError('STORAGE_MARKER_MISSING: no fallback', 5)
        if self.backend == 'sqlite':
            from .sqlite_store import SQLiteStore
            self.store = SQLiteStore(repo.data)

    @classmethod
    def create(cls, repo, state):
        """Only production new-run entry points opt in; fixture/legacy saves stay JSON."""
        from .sqlite_store import SQLiteStore, sync_directory
        state['state_backend'] = 'sqlite'
        journal = cls(repo, state['run_id'])
        if journal.path.exists():
            raise DeliveryError('STORAGE_RUN_EXISTS: refusing backend switch', 5)
        journal.path.mkdir(parents=True, mode=0o700)
        # Marker precedes database creation; interruption can never look legacy.
        fd = os.open(journal.marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump({'backend': 'sqlite', 'schema_version': 1, 'run_id': state['run_id']}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        sync_directory(journal.path)
        sync_directory(journal.path.parent)
        journal.backend = 'sqlite'
        journal.store = SQLiteStore(repo.data)
        if not journal.store.path.exists() and any(p != journal.marker for p in (repo.data/'runs').glob('*/backend.json')):
            raise DeliveryError('STORAGE_UNAVAILABLE: missing database for existing runs', 5)
        journal.store.initialize()
        journal.revision = journal.store.create(state)
        atomic_json(journal.state_path, normalize_state(state))  # Diagnostic export only.
        return journal

    def reserve_attempt(self, state, attempt_id, seconds, kind):
        self.check_backend()
        if self.backend != 'sqlite':
            self.save(state)
            return
        if self.revision is None:
            raise DeliveryError('STORAGE_NOT_LOADED: load before mutation', 5)
        normalized = normalize_state(state)
        if self.pending:
            committed, _ = self.store.load(self.path.name)
            normalized['checks'] = committed.get('checks', [])
        self.revision = self.store.update(normalized, self.revision,
            reservations=[(attempt_id, {'seconds': seconds, 'kind': kind})])
        atomic_json(self.state_path, normalized)

    def check_backend(self):
        if self.backend == 'sqlite':
            expected = {'backend': 'sqlite', 'schema_version': 1, 'run_id': self.path.name}
            if not self.marker.exists() or read_json(self.marker) != expected:
                raise DeliveryError('STORAGE_MARKER_INVALID: backend is immutable', 5)
        elif self.marker.exists():
            raise DeliveryError('STORAGE_MARKER_INVALID: backend switch forbidden', 5)

    def queue_attempt(self, attempt_id, execution, artifact_paths):
        if self.backend == 'sqlite':
            from .evidence import durable_artifacts
            if not (self.path/artifact_paths[0]/'manifest.json').is_file():
                raise DeliveryError('EVIDENCE_INVALID: executor manifest missing', 5)
            artifacts = durable_artifacts(self.path, artifact_paths)
            receipt = {'attempt_id': attempt_id, 'artifacts': artifacts} if execution['status'] in ('passed','completed') else None
            self.pending.append((attempt_id, execution, receipt))

    def reconcile_attempts(self, state):
        if self.backend == 'sqlite':
            value, self.revision = self.store.reconcile(state, self.revision)
            state.update(value)

    def verify_receipts(self):
        if self.backend == 'sqlite':
            self.store.load(self.path.name)  # Deleted/unavailable runs never supply receipts.
            from .evidence import verify_artifacts
            for attempt in self.store.attempts(self.path.name):
                if attempt['receipt']:
                    verify_artifacts(self.path, attempt['receipt']['artifacts'])

    def load(self):
        self.check_backend()
        if self.backend == 'sqlite':
            state, self.revision = self.store.load(self.path.name)
            return state
        return normalize_state(read_json(self.state_path))

    def save(self, state, publish=False):
        self.check_backend()
        normalized=normalize_state(state)
        if self.backend == 'sqlite':
            if self.revision is None:
                raise DeliveryError('STORAGE_NOT_LOADED: load before mutation', 5)
            if publish:
                from .evidence import verify_artifacts
                for _, _, receipt in self.pending:
                    if receipt:
                        verify_artifacts(self.path, receipt['artifacts'])
            elif self.pending:
                committed, _ = self.store.load(self.path.name)
                normalized['checks'] = committed.get('checks', [])
            self.revision = self.store.update(normalized, self.revision,
                publications=self.pending if publish else (), outcome=self.pending_outcome)
            if publish:
                self.pending.clear()
            if self.pending_outcome:
                from .outcomes import export
                outcome = self.pending_outcome
                self.pending_outcome = None
                try:
                    export(self, outcome)
                except OSError:
                    pass  # Committed metadata stays authoritative.
            try:
                atomic_json(self.state_path, normalized)
            except OSError:
                pass  # Diagnostic export failure cannot undo an authoritative commit.
            return
        if self.state_path.exists():
            original=read_json(self.state_path)
            normalize_state(original)  # Unknown versions must never be overwritten.
            if 'supervisor' in original.get('config', {}):
                attached_backup = self.path/'migration-backups'/'attached-config-state.json'
                if not attached_backup.exists():
                    atomic_json(attached_backup, original)
            backup=self.path/'migration-backups'/'state-v1.json'
            if original.get('state_version',1)==1 and not backup.exists():
                atomic_json(backup,original)
        atomic_json(self.state_path, normalized)

    def event(self, kind, **fields):
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Only normalized metadata; never raw model streams or reasoning.
        with open(self.path / 'events.jsonl', 'a', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
            stream.write(json.dumps({'time': time.time(), 'type': kind, **fields}, ensure_ascii=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
