"""Coarse whole-run maintenance. Callers hold the repository lock throughout.

No SQL transaction spans filesystem deletion. Legacy and ambiguous data never
become eligible through this module, including under disk pressure.
"""
import json
import os
from pathlib import Path
import shutil
import stat
import time

from .config import DeliveryError
from .sqlite_store import SQLiteStore, encoded
from .storage import alive

MAX_SWEEP_RUNS = 16


def directory_identity(path):
    info = Path(path).lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise DeliveryError('RETENTION_IDENTITY: target is not a directory', 5)
    return [info.st_dev, info.st_ino]


def safe_root(repo):
    root = repo.data / 'runs'
    if repo.data.resolve() != repo.data or root.is_symlink():
        raise DeliveryError('RETENTION_IDENTITY: unsafe storage root', 5)
    return root


def owned(repo, run_id):
    from .storage import Journal
    root = safe_root(repo)
    journal = Journal(repo, run_id)
    if journal.path.parent != root or journal.backend != 'sqlite' or journal.path.is_symlink():
        raise DeliveryError('RETENTION_OWNERSHIP: unknown or legacy target', 5)
    actual = directory_identity(journal.path)
    if actual[0] != directory_identity(root)[0]:
        raise DeliveryError('RETENTION_IDENTITY: mounted run is protected', 5)
    return actual


def protection(state, attempts, active_run=None):
    reasons = []
    if state.get('run_id') == active_run:
        reasons.append('active-run')
    for key in ('runner_process', 'active_process'):
        owner = state.get(key)
        if owner and (not isinstance(owner, dict) or not owner.get('start') or not owner.get('pid')):
            reasons.append('unknown-process')
        elif alive(owner):
            reasons.append(key)
    for key in ('pin', 'pinned', 'pending_import', 'storage_recovery', 'writer_candidate',
                'inflight_phase', 'pending_recovery', 'active_dependencies'):
        if state.get(key):
            reasons.append(key)
    if any(a['status'] != 'published' for a in attempts):
        reasons.append('unfinished-attempt')
    if state.get('status') not in ('PASSED', 'FAILED', 'CANCELLED'):
        reasons.append('unfinished-run')
    return reasons


def finalize(repo, run_id):
    """Explicit declaration of disposability, never inferred from failure alone."""
    from .storage import Journal
    journal = Journal(repo, run_id)
    if journal.backend != 'sqlite':
        raise DeliveryError('RETENTION_PROTECTED: legacy run', 5)
    state = journal.load()
    reasons = protection(state, journal.store.attempts(run_id))
    if reasons:
        raise DeliveryError('RETENTION_PROTECTED: ' + ','.join(reasons), 5)
    state['retention_finalized'] = {'at': time.time(), 'identity': owned(repo, run_id)}
    journal.save(state)


def inventory(repo, active_run=None, keep_success=2, keep_failed=5):
    store = SQLiteStore(repo.data)
    root = safe_root(repo)
    if not store.path.exists():
        return {'status': 'initialization-required', 'runs': [], 'candidates': []}
    # A hot journal may require SQLite to write even on opening a read-only DB.
    # Conservatively report it before opening: preview never performs recovery.
    journal = repo.data / 'state.sqlite3-journal'
    if journal.exists() and journal.stat().st_size:
        return {'status': 'recovery-required', 'runs': [], 'candidates': []}
    with store.connection() as db:
        rows = db.execute('SELECT run_id,state,available FROM runs').fetchall()
        intents = db.execute("SELECT run_id FROM deletion_intents WHERE status='pending'").fetchall()
        unfinished = {r[0] for r in db.execute("SELECT DISTINCT run_id FROM attempts WHERE status!='published'")}
    records = {}
    for run_id, raw, available in rows:
        state = json.loads(raw)
        reasons = protection(state, [{'status':'uncertain'}] if run_id in unfinished else [], active_run)
        finalized = state.get('retention_finalized')
        if not finalized:
            reasons.append('not-finalized')
        if not available:
            reasons.append('unavailable')
        try:
            actual = owned(repo, run_id)
            if finalized and actual != finalized.get('identity'):
                reasons.append('identity-mismatch')
        except (DeliveryError, OSError):
            reasons.append('ownership-unknown')
        records[run_id] = {'run_id':run_id, 'reasons':reasons,
                           'success':state.get('status') == 'PASSED',
                           'finalized_at':finalized.get('at', 0) if finalized else 0}
    if root.exists():
        for path in root.iterdir():
            if path.name not in records:
                records[path.name] = {'run_id':path.name, 'reasons':['legacy-or-unknown']}
    candidates = []
    for success, keep in ((True, keep_success), (False, keep_failed)):
        eligible = sorted((r for r in records.values() if not r['reasons'] and r['success'] == success),
                          key=lambda r: (r['finalized_at'], r['run_id']), reverse=True)
        for record in eligible[:keep]:
            record['reasons'].append('retained')
        candidates.extend(r['run_id'] for r in eligible[keep:])
    usage = shutil.disk_usage(repo.data)
    return {'status':'recovery-required' if intents else 'ready',
            'runs':list(records.values()), 'candidates':candidates,
            'pending_deletions':[r[0] for r in intents],
            'keep_success':keep_success, 'keep_failed':keep_failed,
            'filesystem':{'free_bytes':usage.free, 'total_bytes':usage.total,
                          'required_reserve':reserve_bytes(usage.total)}}


def accounting(repo, view):
    """Allocated bytes once per inode, never follow links or external caches."""
    seen = set()
    totals = {'evidence':0, 'recoverable_work':0, 'cache':0, 'protected_metadata':0}
    protected = 0
    candidates = set(view.get('candidates', []))
    def visit(path, category, is_protected):
        nonlocal protected
        info = path.lstat()
        inode = (info.st_dev, info.st_ino)
        if inode in seen:
            return
        seen.add(inode)
        size = getattr(info, 'st_blocks', None)
        size = info.st_size if size is None else size * 512
        totals[category] += size
        if is_protected:
            protected += size
        if stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                child_category = category
                if category != 'protected_metadata':
                    relative = child.relative_to(repo.data / 'runs')
                    parts = relative.parts[1:]
                    child_category = ('evidence' if parts and parts[0] in ('evidence','attempts') else
                                      'cache' if 'cache' in parts else 'recoverable_work')
                visit(child, child_category, is_protected)
    root = safe_root(repo)
    # Protected database/recovery links win attribution over run-local links.
    if repo.data.exists():
        for path in repo.data.iterdir():
            if path != root:
                visit(path, 'protected_metadata', True)
    if root.exists():
        # Protected links win attribution when an inode spans multiple runs.
        for path in sorted(root.iterdir(), key=lambda p: p.name in candidates):
            visit(path, 'recoverable_work', path.name not in candidates)
    return {**totals, 'total':sum(totals.values()), 'protected':protected,
            'external_cache':'outside scope; not measured or deleted',
            'measurement':'allocated bytes; hard links counted once; no relocation credit'}


def _empty_directory(fd):
    """fd-relative, no-follow traversal; a replaced child is never traversed."""
    info = os.fstat(fd)
    if info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) & 0o700 != 0o700:
        # Only the already identity-checked directory inode is changed. Worker
        # homes/caches can contain owner-created read-only directories.
        os.fchmod(fd, stat.S_IMODE(info.st_mode) | 0o700)
    for name in os.listdir(fd):
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                current = os.fstat(child)
                if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
                    raise DeliveryError('RETENTION_IDENTITY: child replaced', 5)
                if current.st_dev != os.fstat(fd).st_dev:
                    raise DeliveryError('RETENTION_IDENTITY: mounted child is protected', 5)
                _empty_directory(child)
                after = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if (after.st_dev, after.st_ino) != (current.st_dev, current.st_ino):
                    raise DeliveryError('RETENTION_IDENTITY: child replaced', 5)
                os.rmdir(name, dir_fd=fd)
            finally:
                os.close(child)
        else:
            os.unlink(name, dir_fd=fd)  # Links themselves, never their targets.
    os.fsync(fd)


def delete_target(repo, run_id, intent):
    if not run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in run_id):
        raise DeliveryError('RETENTION_IDENTITY: invalid target name', 5)
    root = safe_root(repo)
    if directory_identity(root) != intent['parent_identity']:
        raise DeliveryError('RETENTION_IDENTITY: parent replaced', 5)
    parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        opened_parent = os.fstat(parent)
        if [opened_parent.st_dev, opened_parent.st_ino] != intent['parent_identity']:
            raise DeliveryError('RETENTION_IDENTITY: parent replaced', 5)
        try:
            info = os.stat(run_id, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return 'already-absent'
        if not stat.S_ISDIR(info.st_mode) or [info.st_dev, info.st_ino] != intent['identity']:
            raise DeliveryError('RETENTION_IDENTITY: target replaced; preserved', 5)
        fd = os.open(run_id, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            opened = os.fstat(fd)
            if [opened.st_dev, opened.st_ino] != intent['identity']:
                raise DeliveryError('RETENTION_IDENTITY: target replaced; preserved', 5)
            _empty_directory(fd)
            current = os.stat(run_id, dir_fd=parent, follow_symlinks=False)
            if [current.st_dev, current.st_ino] != intent['identity']:
                raise DeliveryError('RETENTION_IDENTITY: target replaced; preserved', 5)
            os.rmdir(run_id, dir_fd=parent)
            os.fsync(parent)
        finally:
            os.close(fd)
        return 'removed'
    finally:
        os.close(parent)


def finish_intent(repo, run_id, intent):
    before = shutil.disk_usage(repo.data).free
    observed = delete_target(repo, run_id, intent)
    intent.update(observed=observed, finished_at=time.time(),
                  reclaimed_bytes=max(0, shutil.disk_usage(repo.data).free - before))
    with SQLiteStore(repo.data).connection(True) as db:
        # Retain a compact tombstone, not unusable artifact receipts/state blobs.
        for table in ('attempts','outcomes','review_bindings','config_snapshots'):
            db.execute(f'DELETE FROM {table} WHERE run_id=?', (run_id,))
        db.execute('UPDATE runs SET state=?,revision=revision+1 WHERE run_id=? AND available=0',
                   (encoded({'run_id':run_id, 'deleted':True}), run_id))
        db.execute("UPDATE deletion_intents SET status='complete',payload=? WHERE run_id=?",
                   (encoded(intent), run_id))
    return intent


def recover(repo):
    store = SQLiteStore(repo.data)
    if not store.path.exists():
        return []
    # Mutating callers hold RepoLock; allow SQLite to roll back a hot journal
    # before reading intents. The transaction ends before filesystem deletion.
    with store.connection(True) as db:
        pending = db.execute("SELECT run_id,payload FROM deletion_intents WHERE status='pending'").fetchall()
    return [finish_intent(repo, run_id, json.loads(raw)) for run_id, raw in pending]


def sweep(repo, active_run=None, keep_success=2, keep_failed=5):
    recover(repo)
    view = inventory(repo, active_run, keep_success, keep_failed)
    if view['status'] not in ('ready', 'initialization-required'):
        raise DeliveryError('RETENTION_RECOVERY_REQUIRED: cleanup blocked', 5)
    deleted = []
    for run_id in view['candidates'][:MAX_SWEEP_RUNS]:
        identity = owned(repo, run_id)
        store = SQLiteStore(repo.data)
        state, revision = store.load(run_id)
        if (state.get('retention_finalized', {}).get('identity') != identity or
                protection(state, store.attempts(run_id), active_run)):
            raise DeliveryError('RETENTION_IDENTITY: eligibility changed; preserved', 5)
        intent = {'run_id':run_id, 'identity':identity,
                  'parent_identity':directory_identity(safe_root(repo)), 'started_at':time.time()}
        with store.connection(True) as db:
            row = db.execute('SELECT revision,available FROM runs WHERE run_id=?', (run_id,)).fetchone()
            if row != (revision, 1):
                raise DeliveryError('RETENTION_IDENTITY: eligibility changed; preserved', 5)
            db.execute('INSERT INTO deletion_intents VALUES (?,?,\'pending\')', (run_id, encoded(intent)))
            db.execute('UPDATE runs SET available=0,revision=revision+1 WHERE run_id=? AND available=1', (run_id,))
        # Intent/unavailability committed before touching a single file.
        deleted.append(finish_intent(repo, run_id, intent))
    return deleted


def reserve_bytes(total):
    raw = os.environ.get('AGENT_DELIVERY_RESERVE_BYTES')
    if raw is None:
        return max(10 * 1024**3, (total + 9) // 10)
    try:
        value = int(raw)
    except ValueError as exc:
        raise DeliveryError('DISK_RESERVE_INVALID: nonnegative byte count required', 5) from exc
    if value < 0:
        raise DeliveryError('DISK_RESERVE_INVALID: nonnegative byte count required', 5)
    return value


class CleanupBoundary:
    """Share one bounded sweep until the pending allocation succeeds.

    Startup and phase transitions may spend this sweep before the reserve check.
    Keep its complete deletion result for that check's pressure diagnostic.
    """
    def __init__(self, repo, active_run):
        self.repo, self.active_run = repo, active_run
        self.deleted = None

    def sweep(self):
        if self.deleted is None:
            self.deleted = sweep(self.repo, self.active_run)
        return self.deleted


def ensure_reserve(repo, destination, active_run=None, cleanup=None):
    path = Path(destination)
    while not path.exists():
        path = path.parent
    usage = shutil.disk_usage(path)
    required = reserve_bytes(usage.total)
    result = {'destination':str(path), 'free_bytes':usage.free, 'required_reserve':required}
    if usage.free < required:
        result['deleted'] = cleanup.sweep() if cleanup is not None else sweep(repo, active_run)
        result['free_bytes'] = shutil.disk_usage(path).free
    if cleanup is not None and cleanup.deleted is not None:
        result['deleted'] = cleanup.deleted
    if result['free_bytes'] < required:
        view = inventory(repo, active_run)
        result['protected_usage'] = accounting(repo, view)['protected']
        raise DeliveryError('DISK_PRESSURE: ' + encoded(result) + '; explicit resume required', 5)
    return result
