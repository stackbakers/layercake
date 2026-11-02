"""Durable process supervision for core imports.

A prepared attempt is deliberately not retried automatically: a parent can die
between fork and child registration. Each process opens its own journal handles.
"""
from __future__ import annotations

import json
import hashlib
import os
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, is_dataclass

from mdma.source_claim import SourceBusyError, claim_device, device_claim_key
from mdma.state import StateStore


def _identity(pid):
    """Return boot and kernel start time; None means identity cannot be read."""
    try:
        with open('/proc/sys/kernel/random/boot_id', encoding='ascii') as f:
            boot = f.read().strip()
        with open(f'/proc/{pid}/stat', encoding='ascii') as f:
            stat = f.read()
        fields = stat[stat.rfind(')') + 2:].split()
        return boot, int(fields[19]), fields[0]
    except (OSError, ValueError, IndexError):
        return None


def _identity_state(boot, pid, ticks):
    if not boot or not pid or ticks is None:
        return 'unknown'
    try:
        with open('/proc/sys/kernel/random/boot_id', encoding='ascii') as f:
            if f.read().strip() != boot:
                return 'dead'
    except OSError:
        return 'unknown'
    identity = _identity(pid)
    if identity is None:
        try:
            os.stat(f'/proc/{pid}')
        except FileNotFoundError:
            return 'dead'
        except OSError:
            return 'unknown'
        return 'unknown'
    if identity[0] != boot or identity[1] != ticks or identity[2] in ('Z', 'X'):
        return 'dead'
    return 'live'


def _claim_free(number):
    try:
        with claim_device(number):
            return True
    except (SourceBusyError, OSError):
        return False


def _source_identity(device):
    # Match the scheduler's observable identity, not its process-local counter.
    return [device[key] for key in ('object_path', 'reader', 'reader_serial',
                                    'device_number', 'uuid')] + [list(device['media_generation'])]


def _inventory_fingerprint(plan, root):
    """Hash an unambiguous raw-path inventory, freshly reading every selected file."""
    from mdma.sourceio import hash_source
    if not plan.complete or any(e.classification == 'unreadable' for e in plan.entries):
        raise ValueError('source inventory is incomplete')
    digest = hashlib.sha256(b'mdma-selected-inventory-v1\0')
    selected = [e for e in plan.entries if e.classification in ('media', 'sidecar')]
    for entry in sorted(selected, key=lambda e: e.rel_path):
        observed = hash_source(os.path.join(os.fsencode(root), entry.rel_path))
        if (entry.size != observed.size or entry.mtime_ns != observed.mtime_ns or
                entry.mode != os.lstat(os.path.join(os.fsencode(root), entry.rel_path)).st_mode or
                entry.sha256 != observed.sha256):
            raise ValueError('source changed during inventory')
        fields = (entry.rel_path, entry.classification.encode('ascii'),
                  str(entry.size).encode(), str(entry.mtime_ns).encode(),
                  str(entry.mode).encode(), observed.sha256.encode('ascii'))
        for field in fields:
            digest.update(len(field).to_bytes(8, 'big'))
            digest.update(field)
    return digest.hexdigest()


def _configuration_fingerprint(config):
    encoded = json.dumps(config, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=True).encode('ascii')
    return hashlib.sha256(encoded).hexdigest()


class CancellationRequested(Exception):
    """A durable cancellation request observed at a safe core boundary."""


def _invalidate_projection(event):
    """Require the bridge to publish a fresh policy after a state change."""
    event.pop('_public_projection', None)


def _check_cancel(store, job_id, attempt):
    with store.transaction() as db:
        row = db.execute('SELECT cancel_requested FROM service_jobs WHERE job_id=? AND current_attempt=?',
                         (job_id, attempt)).fetchone()
    if row is None or row[0]:
        raise CancellationRequested('cancellation requested')


def _transition(db, job_id, attempt, outcome, *, result=None, force=False):
    """Publish a lifecycle change and its authoritative snapshot atomically."""
    row = db.execute('SELECT outcome,phase,sequence,snapshot FROM service_jobs WHERE job_id=? AND current_attempt=?',
                     (job_id, attempt)).fetchone()
    if row is None or (not force and row[0] == outcome):
        return False
    try:
        event = json.loads(row[3]) if row[3] else {}
        if not isinstance(event, dict):
            event = {}
    except (ValueError, TypeError):
        event = {}
    _invalidate_projection(event)
    event.update({'schema': 'mdma.progress-event', 'version': 1, 'job_id': job_id,
                  'sequence': row[2] + 1, 'phase': outcome, 'outcome': outcome,
                  '_service_outcome': outcome})
    event.setdefault('issues', [])
    if result is not None:
        event['issues'] = result.get('issues', [])
        event['result'] = result
    db.execute('UPDATE service_jobs SET outcome=?,phase=?,sequence=?,snapshot=? WHERE job_id=? AND current_attempt=?',
               (outcome, outcome, event['sequence'], json.dumps(event), job_id, attempt))
    db.execute('INSERT INTO service_events(job_id,sequence,snapshot) VALUES (?,?,?)',
               (job_id, event['sequence'], json.dumps(event)))
    return True


def _wake(fd):
    if fd is not None:
        try:
            os.write(fd, b'\0')
        except (BlockingIOError, BrokenPipeError, OSError):
            pass


class _ProgressRecorder:
    """Persist core observations with a sequence that survives worker attempts."""

    def __init__(self, store, job_id, attempt, clock=time.monotonic, wake_fd=None):
        self.store, self.job_id, self.attempt = store, job_id, attempt
        self.clock = clock
        self.wake_fd = wake_fd
        self.last_time = None
        self.last_phase = None

    def __call__(self, event):
        event = dict(event)
        # The core emits its last event before its final journal update.
        if event.get('outcome') in ('completed', 'incomplete') and event['phase'] in ('completed', 'incomplete'):
            event['phase'], event['outcome'] = 'finalizing', None
        now = self.clock()
        if (self.last_time is not None and now - self.last_time < .25
                and event['phase'] == self.last_phase and not event.get('issues')
                and event.get('outcome') is None):
            return
        with self.store.transaction() as db:
            row = db.execute('SELECT sequence,cancel_requested,snapshot,outcome,phase FROM service_jobs WHERE job_id=? AND current_attempt=?',
                             (self.job_id, self.attempt)).fetchone()
            if row is None or row[1]:
                return
            try:
                projection = json.loads(row[2] or '{}').get('_public_projection')
            except (ValueError, TypeError, AttributeError):
                projection = None
            # Core phases do not change the service outcome or attempt.  The
            # policy projection contains no phase or counters and remains valid.
            if projection is not None:
                event['_public_projection'] = projection
            else:
                _invalidate_projection(event)
            event['_service_outcome'] = row[3]
            event['sequence'] = row[0] + 1
            db.execute('UPDATE service_jobs SET sequence=?,phase=?,snapshot=? WHERE job_id=? AND current_attempt=?',
                       (event['sequence'], event['phase'], json.dumps(event), self.job_id, self.attempt))
            db.execute('INSERT INTO service_events(job_id,sequence,snapshot) VALUES (?,?,?)',
                       (self.job_id, event['sequence'], json.dumps(event)))
        _wake(self.wake_fd)
        self.last_time, self.last_phase = now, event['phase']


class ServiceWorkerManager:
    def __init__(self, store: StateStore):
        self.store = store
        self._children = {}
        self._readers = {}

    def start(self, request):
        """Start a ScheduledImport or mapping with device, profile and generation.

        Optional config_path is used only for the initial import. Device identity
        is revalidated in the worker before acquiring or reading the source.
        """
        if is_dataclass(request):
            request = asdict(request)
        else:
            request = dict(request)
        device = request['device']
        if is_dataclass(device):
            device = asdict(device)
        request['device'] = device
        number = int(device['device_number'])
        identity = _source_identity(device)
        insertion = request.get('insertion_id') or json.dumps(identity, separators=(',', ':'))
        job_id, attempt = str(uuid.uuid4()), str(uuid.uuid4())
        key = device_claim_key(number)
        self.reconcile()
        with self.store.transaction() as db:
            if db.execute("SELECT 1 FROM service_jobs WHERE device_number=? AND outcome IN "
                          "('prepared','running','ownership_pending','identity_unknown','cancellation_pending')", (number,)).fetchone():
                raise SourceBusyError('source has an active or uncertain service worker')
            previous = db.execute("SELECT request FROM service_jobs WHERE device_number=? AND outcome IN ('interrupted','incomplete','failed','waiting','spawn_failed','cancelled')", (number,)).fetchall()
            for (saved_request,) in previous:
                try:
                    saved_identity = _source_identity(json.loads(saved_request)['device'])
                except (ValueError, TypeError, KeyError):
                    # An unreadable old identity cannot safely authorize replacement.
                    raise ValueError('incomplete source identity requires explicit resume')
                if saved_identity == identity:
                    raise ValueError('incomplete insertion requires explicit resume')
            if not _claim_free(number):
                raise SourceBusyError('source is already claimed')
            db.execute('INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)',
                       (job_id, insertion, request['profile'], json.dumps(request), number, key, 'prepared', 'prepared', attempt))
            db.execute('INSERT INTO worker_attempts(attempt_id,job_id,claim_key,lifecycle) VALUES (?,?,?,?)', (attempt, job_id, key, 'prepared'))
            _transition(db, job_id, attempt, 'prepared', force=True)
        self._spawn(job_id, attempt)
        return job_id

    def _spawn(self, job_id, attempt):
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            child = subprocess.Popen([sys.executable, '-m', 'mdma.service_workers', str(self.store.path), job_id, attempt, str(write_fd)],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True, close_fds=True, pass_fds=(write_fd,))
            self._children[attempt] = child
            self._readers[read_fd] = attempt
        except OSError as exc:
            os.close(read_fd)
            with self.store.transaction() as db:
                db.execute("UPDATE worker_attempts SET lifecycle='spawn_failed' WHERE attempt_id=? AND lifecycle='prepared'", (attempt,))
                _transition(db, job_id, attempt, 'spawn_failed', result={'error': str(exc)})
            raise
        finally:
            os.close(write_fd)

    def reader_fds(self):
        return tuple(self._readers)

    def drain_events(self, fd):
        if fd not in self._readers:
            raise ValueError("unknown worker event descriptor")
        while True:
            try:
                data = os.read(fd, 4096)
            except BlockingIOError:
                break
            if not data:
                os.close(fd)
                del self._readers[fd]
                break

    def list_events_since(self, job_id, sequence=0):
        with self.store.transaction() as db:
            rows = db.execute("SELECT snapshot FROM service_events WHERE job_id=? AND sequence>? ORDER BY sequence",
                              (job_id, sequence)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def resume(self, job_id):
        self.reconcile()
        attempt = str(uuid.uuid4())
        with self.store.transaction() as db:
            row = db.execute('SELECT outcome,device_number,claim_key,core_job_id FROM service_jobs WHERE job_id=?', (job_id,)).fetchone()
            if row is None:
                raise ValueError('unknown service job')
            outcome, number, key, core = row
            if outcome not in ('interrupted', 'failed', 'waiting', 'incomplete', 'spawn_failed', 'cancelled'):
                raise ValueError('job is not resumable')
            if db.execute("SELECT 1 FROM service_jobs WHERE device_number=? AND job_id<>? AND outcome IN ('prepared','running','ownership_pending','identity_unknown','cancellation_pending')", (number, job_id)).fetchone() or not _claim_free(number):
                raise SourceBusyError('source has an active or uncertain owner')
            db.execute("UPDATE service_jobs SET cancel_requested=0,current_attempt=? WHERE job_id=?", (attempt, job_id))
            db.execute('INSERT INTO worker_attempts(attempt_id,job_id,claim_key,lifecycle) VALUES (?,?,?,?)', (attempt, job_id, key, 'prepared'))
            _transition(db, job_id, attempt, 'prepared')
        self._spawn(job_id, attempt)
        return job_id

    def cancel(self, job_id):
        """Request cancellation without signalling or releasing a live owner."""
        with self.store.transaction() as db:
            row = db.execute('SELECT outcome,sequence FROM service_jobs WHERE job_id=?', (job_id,)).fetchone()
            if row is None:
                raise ValueError('unknown service job')
            if row[0] not in ('prepared', 'running', 'ownership_pending', 'identity_unknown', 'cancellation_pending'):
                raise ValueError('job is not cancellable')
            if row[0] != 'cancellation_pending':
                db.execute('UPDATE service_jobs SET cancel_requested=1 WHERE job_id=?', (job_id,))
                attempt = db.execute('SELECT current_attempt FROM service_jobs WHERE job_id=?', (job_id,)).fetchone()[0]
                _transition(db, job_id, attempt, 'cancellation_pending')
        return next(row for row in self.reconcile() if row['job_id'] == job_id)

    def poll(self):
        return self.reconcile()

    def reconcile(self):
        exited = [attempt for attempt, child in self._children.items()
                  if child.poll() is not None]
        with self.store.transaction() as db:
            for old_attempt in exited:
                db.execute("UPDATE worker_attempts SET lifecycle='exited' WHERE attempt_id=? AND lifecycle IN ('prepared','running') AND NOT EXISTS (SELECT 1 FROM service_jobs WHERE current_attempt=?)", (old_attempt, old_attempt))
            rows = db.execute('SELECT s.job_id,s.device_number,s.outcome,s.current_attempt,w.boot_id,w.pid,w.start_ticks,w.lifecycle,s.cancel_requested FROM service_jobs s LEFT JOIN worker_attempts w ON w.attempt_id=s.current_attempt').fetchall()
            for job, number, outcome, attempt, boot, pid, ticks, lifecycle, cancelled in rows:
                # create_job commits independently; recover a crash in the gap
                # before the service row acquired its core reference.
                db.execute('UPDATE service_jobs SET core_job_id=job_id WHERE job_id=? AND core_job_id IS NULL AND EXISTS (SELECT 1 FROM jobs WHERE jobs.job_id=service_jobs.job_id)', (job,))
                state = 'dead' if lifecycle == 'exited' or attempt in exited else _identity_state(boot, pid, ticks)
                if outcome not in ('prepared', 'running', 'ownership_pending', 'identity_unknown', 'cancellation_pending'):
                    # The outcome may be committed before the worker actually exits.
                    # Publish that exit exactly once, in the same transaction as the
                    # lifecycle update, so clients observe a new sequence.
                    if state == 'dead' and lifecycle not in (None, 'exited', 'spawn_failed'):
                        db.execute("UPDATE worker_attempts SET lifecycle='exited' WHERE attempt_id=?", (attempt,))
                        _transition(db, job, attempt, outcome, force=True)
                    continue
                if cancelled:
                    new = 'cancelled' if state == 'dead' and _claim_free(number) else 'cancellation_pending'
                elif state == 'live':
                    new = 'running'
                elif state == 'unknown':
                    new = 'identity_unknown'
                elif not _claim_free(number):
                    new = 'ownership_pending'
                else:
                    new = 'interrupted'
                _transition(db, job, attempt, new)
                if state == 'dead':
                    db.execute("UPDATE worker_attempts SET lifecycle='exited' WHERE attempt_id=?", (attempt,))
            db.row_factory = __import__('sqlite3').Row
            result = [dict(row) for row in db.execute('SELECT * FROM service_jobs ORDER BY rowid')]
        for attempt in exited:
            del self._children[attempt]
        return result


def _run_worker(store, job_id, attempt, wake_fd=None):
    identity = _identity(os.getpid())
    if identity is None:
        return 1
    with store.transaction() as db:
        row = db.execute('SELECT request,core_job_id FROM service_jobs WHERE job_id=? AND current_attempt=?', (job_id, attempt)).fetchone()
        if row is None:
            return 1
        updated = db.execute("UPDATE worker_attempts SET boot_id=?,pid=?,start_ticks=?,lifecycle='running' WHERE attempt_id=? AND lifecycle='prepared'", (identity[0], os.getpid(), identity[1], attempt)).rowcount
        if not updated:
            return 1
        if not db.execute('SELECT cancel_requested FROM service_jobs WHERE job_id=? AND current_attempt=?', (job_id, attempt)).fetchone()[0]:
            _transition(db, job_id, attempt, 'running')
    _wake(wake_fd)
    request, core = json.loads(row[0]), row[1]
    recorder = _ProgressRecorder(store, job_id, attempt, wake_fd=wake_fd)
    def phase(name):
        recorder({'schema': 'mdma.progress-event', 'version': 1, 'job_id': job_id,
                  'phase': name, 'outcome': None, 'issues': [],
                  'files_completed': 0, 'files_total': None,
                  'transferred_bytes': 0, 'verified_bytes': 0, 'total_bytes': None})
    claim = None
    inventory_fingerprint = configuration_fingerprint = confirmed_job_id = None
    try:
        _check_cancel(store, job_id, attempt)
        from mdma.removable import UDisks, DeviceError
        from mdma.sourceio import guarded_source
        from mdma.jobs import create_job, resume_job, job_saved_configuration
        from mdma.cli import _backend_from_cfg
        from mdma.ssh_target import backend_from_saved_config, diagnose_backend
        from mdma.config import load_config
        from mdma.planner import plan_import
        expected = request['device']
        adapter = UDisks()
        selected = adapter.select(expected['object_path'])
        def matches(device):
            return (device.object_path == expected['object_path'] and device.device_number == expected['device_number'] and
                    list(device.media_generation) == expected['media_generation'] and device.uuid == expected['uuid'] and
                    device.reader == expected['reader'] and device.reader_serial == expected['reader_serial'])
        if not matches(selected):
            raise DeviceError('medium changed since scheduling')
        claim = claim_device(selected.device_number).acquire()
        device, root, created = adapter.source(selected.object_path)
        if not matches(device):
            raise DeviceError('medium changed while claiming source')
        if created and not os.statvfs(root).f_flag & os.ST_RDONLY:
            raise DeviceError('source mount is not read-only')
        observation = adapter.observation(device, root, created)
        with guarded_source(adapter.guard(observation)):
            _check_cancel(store, job_id, attempt)
            unchanged = False
            if core is None:
                cfg = load_config(request['profile'], request.get('config_path'))
                backend = _backend_from_cfg(cfg)
                phase('scanning')
                plan = plan_import(os.fsencode(root), cfg, phase_callback=phase)
                plan.source.removable_observation = observation
                fingerprint = _inventory_fingerprint(plan, root)
                diagnosis = diagnose_backend(backend)
                if (not diagnosis.initialized or not diagnosis.target_uuid or
                        not all((diagnosis.hardlinks, diagnosis.file_fsync, diagnosis.directory_fsync))):
                    raise ValueError('target identity or durability is unavailable')
                binding = _configuration_fingerprint({'configuration': cfg.resolved(),
                                                       'target_uuid': diagnosis.target_uuid})
                previous_id = request.get('compare_job_id')
                if previous_id:
                    with store.transaction() as db:
                        previous = db.execute("SELECT outcome,inventory_fingerprint,configuration_fingerprint,confirmed_job_id FROM service_jobs WHERE job_id=?", (previous_id,)).fetchone()
                    if not previous or previous[0] != 'completed' or not previous[1] or not previous[2]:
                        raise ValueError('previous confirmation is unavailable')
                    unchanged = previous[1] == fingerprint and previous[2] == binding
                if unchanged:
                    inventory_fingerprint, configuration_fingerprint = fingerprint, binding
                    confirmed_job_id = previous[3] or previous_id
                    snapshot = {'confirmed_job_id': confirmed_job_id,
                                'observation': 'unchanged', 'copied': False,
                                'verified': False}
                    outcome = 'completed'
                else:
                    create_job(store, backend, plan, job_id=job_id)
                    with store.transaction() as db:
                        db.execute('UPDATE service_jobs SET core_job_id=? WHERE job_id=? AND current_attempt=?', (job_id, job_id, attempt))
            else:
                saved = job_saved_configuration(store, job_id)
                backend = backend_from_saved_config(saved, saved.get('transfer', {}).get('timeout_seconds', 30.0))
                from mdma.models import ImportPlan
                with store.transaction() as db:
                    saved_plan, target_uuid = db.execute('SELECT saved_plan,target_uuid FROM jobs WHERE job_id=?', (job_id,)).fetchone()
                plan = ImportPlan.from_json(json.loads(saved_plan))
                binding = _configuration_fingerprint({'configuration': saved, 'target_uuid': target_uuid})
            if not unchanged:
                result = resume_job(store, backend, job_id, source_claim=claim,
                                    progress=recorder,
                                    cancellation_check=lambda: _check_cancel(store, job_id, attempt))
                outcome = result.status
                if result.backend_errors:
                    outcome = ('failed' if any(error['outcome'] == 'failed' for error in result.backend_errors)
                               else 'waiting')
                snapshot = result.to_json()
                if outcome == 'completed':
                    if core is not None:
                        fingerprint = _inventory_fingerprint(plan, root)
                    with store.transaction() as db:
                        confirmed = {bytes(path): (sha, size) for path, sha, size in db.execute(
                            "SELECT source_path,source_sha256,size FROM inventory_entries WHERE job_id=? AND state='confirmed'", (job_id,))}
                    selected = {e.rel_path: (e.sha256, e.size) for e in plan.entries
                                if e.classification in ('media', 'sidecar')}
                    if confirmed == selected and _inventory_fingerprint(plan, root) == fingerprint:
                        inventory_fingerprint, configuration_fingerprint = fingerprint, binding
    except CancellationRequested as exc:
        outcome, snapshot = 'cancellation_pending', {'error': str(exc)}
    except Exception as exc:
        from mdma.nfs_worker import NfsWorkerPendingError
        from mdma.backend_errors import classify_backend_error
        if claim is not None and isinstance(exc, NfsWorkerPendingError):
            claim.detach()
        error = classify_backend_error(exc, operation='worker')
        outcome = error['outcome']
        snapshot = {'error': error, 'backend_errors': [error]}
    finally:
        if claim is not None:
            claim.release()
    with store.transaction() as db:
        # A descendant may retain a claim even after the core has returned.
        if not _claim_free(request['device']['device_number']):
            outcome = 'ownership_pending'
        cancelled = db.execute('SELECT cancel_requested FROM service_jobs WHERE job_id=? AND current_attempt=?', (job_id, attempt)).fetchone()
        if cancelled and cancelled[0]:
            outcome = 'cancellation_pending'
            db.execute("UPDATE jobs SET status='interrupted' WHERE job_id=? AND status='running'", (job_id,))
        _transition(db, job_id, attempt, outcome, result=snapshot)
        db.execute('UPDATE service_jobs SET inventory_fingerprint=?,configuration_fingerprint=?,confirmed_job_id=? WHERE job_id=? AND current_attempt=?',
                   (inventory_fingerprint if outcome == 'completed' else None,
                    configuration_fingerprint if outcome == 'completed' else None,
                    confirmed_job_id if outcome == 'completed' else None, job_id, attempt))
        db.execute("UPDATE worker_attempts SET lifecycle='finished' WHERE attempt_id=?", (attempt,))
    _wake(wake_fd)
    return 0


if __name__ == '__main__':
    sys.exit(_run_worker(StateStore(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else None))
