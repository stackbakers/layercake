"""Process ownership and restart tests for durable service attempts."""
import json
import os
import signal
import subprocess
import sys
import time
import unittest
import uuid
from unittest.mock import patch

from mdma.service_workers import ServiceWorkerManager, _identity, _identity_state, _ProgressRecorder
from mdma.source_claim import SourceBusyError, device_claim_key
from mdma.state import StateStore
from tests.helpers import BaseCase


class WorkerCase(BaseCase):
    def setUp(self):
        super().setUp()
        self.store = StateStore(os.path.join(self.root, 'state', 'db'))
        self.number = os.stat(self.root).st_dev
        self.runtime = os.path.join(self.root, 'runtime')
        os.mkdir(self.runtime, 0o700)
        self.environment = patch.dict(os.environ, {'XDG_RUNTIME_DIR': self.runtime})
        self.environment.start()
        self.manager = ServiceWorkerManager(self.store)
        self.children = []
        self.orphans = []

    def tearDown(self):
        for child in list(self.manager._children.values()):
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
        self.manager.poll()
        for pid in self.orphans:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for child in self.children:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
            if child.stdout:
                child.stdout.close()
        self.environment.stop()
        super().tearDown()

    def request(self):
        return {'device': {'object_path': '/org/freedesktop/UDisks2/block_devices/a',
                           'device_number': self.number, 'media_generation': [],
                           'uuid': 'uuid', 'reader': 'reader', 'reader_serial': 'serial'},
                'profile': 'default', 'generation': 1}

    def insert_attempt(self, pid, state='running'):
        job, attempt = str(uuid.uuid4()), str(uuid.uuid4())
        boot, ticks, _ = _identity(pid)
        with self.store.transaction() as db:
            db.execute('INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)',
                       (job, '1', 'default', json.dumps(self.request()), self.number, device_claim_key(self.number), state, state, attempt))
            db.execute('INSERT INTO worker_attempts VALUES (?,?,?,?,?,?,?)',
                       (attempt, job, boot, pid, ticks, device_claim_key(self.number), 'running'))
        return job

    def process(self, code):
        child = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True)
        self.children.append(child)
        self.assertEqual(child.stdout.readline().strip(), 'ready')
        return child

    def test_terminal_worker_exit_publishes_once_and_preserves_result(self):
        from mdma.service_workers import _transition
        from mdma.service_controller import ServiceController, ServiceConfig
        from mdma.service_dbus import SessionAdapter, WorkerEventBridge
        from types import SimpleNamespace
        for outcome in ('waiting', 'completed', 'failed', 'cancelled'):
            with self.subTest(outcome=outcome):
                job = self.insert_attempt(os.getpid(), outcome)
                with self.store.transaction() as db:
                    attempt = db.execute('SELECT current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0]
                    _transition(db, job, attempt, outcome, result={'marker': 'preserved'}, force=True)
                controller = ServiceController(ServiceConfig(concurrency=10), self.store, None, devices=lambda: [])
                controller.manager = self.manager
                controller._rows = self.manager.poll()
                adapter = SessionAdapter(controller, lambda: [])
                seen = []
                glib = SimpleNamespace(timeout_add=lambda *args: 1, source_remove=lambda *args: None)
                bridge = WorkerEventBridge(controller, adapter, glib, lambda *args: seen.append(args), lambda row: None)
                with patch('mdma.service_workers._claim_free', return_value=True), patch('mdma.service_dbus._claim_free', return_value=True):
                    bridge.replay()
                    before = json.loads(adapter.call('GetJob', 1, job))
                    self.assertEqual(before['worker_state'], 'running')
                    if outcome == 'waiting':
                        self.assertFalse(before['actions']['resume']['allowed'])
                    with patch('mdma.service_workers._identity_state', return_value='dead'), patch('mdma.service_dbus._identity_state', return_value='dead'):
                        # A read before reconciliation still uses the published state.
                        self.assertEqual(json.loads(adapter.call('GetJob', 1, job))['sequence'], before['sequence'])
                        self.assertEqual(json.loads(adapter.call('GetJob', 1, job))['worker_state'], 'running')
                        controller._rows = self.manager.poll()
                        bridge.replay()
                        after = json.loads(adapter.call('GetJob', 1, job))
                        self.assertGreater(after['sequence'], before['sequence'])
                        self.assertEqual(after['worker_state'], 'stopped')
                        if outcome == 'waiting':
                            self.assertTrue(after['actions']['resume']['allowed'])
                        self.assertEqual(json.loads(seen[-1][2])['sequence'], after['sequence'])
                        self.assertEqual(json.loads(seen[-1][2])['worker_state'], 'stopped')
                        controller._rows = self.manager.poll()
                        self.assertEqual(json.loads(adapter.call('GetJob', 1, job))['sequence'], after['sequence'])
                        with self.store.transaction() as db:
                            event = json.loads(db.execute('SELECT snapshot FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0])
                        self.assertEqual(event['result']['marker'], 'preserved')
                # Isolate subtests from other active fixtures on the same source.
                with self.store.transaction() as db:
                    db.execute('DELETE FROM service_events WHERE job_id=?', (job,))
                    db.execute('DELETE FROM worker_attempts WHERE job_id=?', (job,))
                    db.execute('DELETE FROM service_jobs WHERE job_id=?', (job,))

    def test_completed_inventory_is_rechecked_under_claim_without_copy(self):
        from types import SimpleNamespace
        from mdma.service_workers import (_run_worker, _inventory_fingerprint,
                                           _configuration_fingerprint)
        plan = SimpleNamespace(complete=True, entries=[], source=SimpleNamespace())
        cfg = SimpleNamespace(resolved=lambda: {'rules': {'exclude_globs': []}})
        fingerprint = _inventory_fingerprint(plan, self.root)
        binding = _configuration_fingerprint({'configuration': cfg.resolved(), 'target_uuid': 'target'})
        old = self.insert_attempt(os.getpid(), 'completed')
        job = self.insert_attempt(os.getpid(), 'prepared')
        with self.store.transaction() as db:
            db.execute('UPDATE service_jobs SET inventory_fingerprint=?,configuration_fingerprint=? WHERE job_id=?', (fingerprint, binding, old))
            request, attempt = db.execute('SELECT request,current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()
            request = json.loads(request)
            request['compare_job_id'] = old
            db.execute('UPDATE service_jobs SET request=? WHERE job_id=?', (json.dumps(request), job))
            db.execute("UPDATE worker_attempts SET lifecycle='prepared' WHERE attempt_id=?", (attempt,))
        device = SimpleNamespace(**request['device'])
        adapter = SimpleNamespace(select=lambda _: device,
                                  source=lambda _: (device, self.root, False),
                                  observation=lambda *args: object(),
                                  guard=lambda _: lambda: None)
        diagnosis = SimpleNamespace(initialized=True, target_uuid='target', hardlinks=True,
                                    file_fsync=True, directory_fsync=True)
        with (patch('mdma.removable.UDisks', return_value=adapter),
              patch('mdma.service_workers.os.statvfs', return_value=SimpleNamespace(f_flag=os.ST_RDONLY)),
              patch('mdma.config.load_config', return_value=cfg),
              patch('mdma.cli._backend_from_cfg', return_value=object()),
              patch('mdma.ssh_target.diagnose_backend', return_value=diagnosis),
              patch('mdma.planner.plan_import', return_value=plan),
              patch('mdma.jobs.create_job') as create):
            self.assertEqual(_run_worker(self.store, job, attempt), 0)
        create.assert_not_called()
        with self.store.transaction() as db:
            row = db.execute('SELECT outcome,confirmed_job_id,inventory_fingerprint,snapshot FROM service_jobs WHERE job_id=?', (job,)).fetchone()
        self.assertEqual(row[:3], ('completed', old, fingerprint))
        self.assertEqual(json.loads(row[3])['result']['observation'], 'unchanged')
        self.assertFalse(json.loads(row[3])['result']['verified'])

    def test_new_mount_must_be_read_only(self):
        from types import SimpleNamespace
        from mdma.service_workers import _run_worker
        job = self.insert_attempt(os.getpid(), 'prepared')
        with self.store.transaction() as db:
            request, attempt = db.execute('SELECT request,current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()
            db.execute("UPDATE worker_attempts SET lifecycle='prepared' WHERE attempt_id=?", (attempt,))
        device = SimpleNamespace(**json.loads(request)['device'])
        adapter = SimpleNamespace(select=lambda _: device,
                                  source=lambda _: (device, self.root, True))
        with (patch('mdma.removable.UDisks', return_value=adapter),
              patch('mdma.service_workers.os.statvfs', return_value=SimpleNamespace(f_flag=0)),
              patch('mdma.planner.plan_import') as plan):
            self.assertEqual(_run_worker(self.store, job, attempt), 0)
        plan.assert_not_called()
        with self.store.transaction() as db:
            outcome, snapshot = db.execute('SELECT outcome,snapshot FROM service_jobs WHERE job_id=?', (job,)).fetchone()
        self.assertEqual(outcome, 'failed')
        self.assertEqual(json.loads(snapshot)['result']['error']['code'], 'backend_error')

    def test_spawn_failure_is_durable(self):
        with patch('mdma.service_workers.subprocess.Popen', side_effect=OSError('spawn failed')):
            with self.assertRaises(OSError):
                self.manager.start(self.request())
        self.assertEqual(self.manager.reconcile()[0]['outcome'], 'spawn_failed')

    def assert_snapshot_consistent(self, row, expected):
        event = json.loads(row['snapshot'])
        self.assertEqual((row['outcome'], row['phase']), (expected, expected))
        self.assertEqual((event['outcome'], event['phase'], event['sequence']),
                         (expected, expected, row['sequence']))

    def test_start_resume_and_registration_publish_lifecycle_snapshots(self):
        from mdma.service_workers import _run_worker
        with patch.object(self.manager, '_spawn'):
            job = self.manager.start(self.request())
        def read():
            with self.store.transaction() as db:
                db.row_factory = __import__('sqlite3').Row
                return dict(db.execute('SELECT * FROM service_jobs WHERE job_id=?', (job,)).fetchone())
        prepared = read()
        self.assert_snapshot_consistent(prepared, 'prepared')
        with self.store.transaction() as db:
            event = json.loads(prepared['snapshot'])
            event.update(sequence=7, phase='waiting', outcome='waiting')
            db.execute("UPDATE service_jobs SET outcome='waiting',phase='waiting',sequence=7,snapshot=? WHERE job_id=?",
                       (json.dumps(event), job))
        with patch.object(self.manager, '_spawn'):
            self.manager.resume(job)
        resumed = read()
        self.assert_snapshot_consistent(resumed, 'prepared')
        self.assertEqual(resumed['sequence'], 8)
        observations = []
        def select(_):
            observations.append(self.manager.poll()[0])
            raise RuntimeError('stop after registration')
        with patch('mdma.removable.UDisks') as adapter:
            adapter.return_value.select.side_effect = select
            self.assertEqual(_run_worker(self.store, job, resumed['current_attempt']), 0)
        running = observations[0]
        self.assert_snapshot_consistent(running, 'running')
        self.assertEqual(running['sequence'], 9)
        terminal = read()
        self.assert_snapshot_consistent(terminal, terminal['outcome'])
        self.assertEqual(terminal['sequence'], 10)

    def test_spawn_failure_publishes_snapshot_and_sequence(self):
        with patch('mdma.service_workers.subprocess.Popen', side_effect=OSError('spawn failed')):
            with self.assertRaises(OSError):
                self.manager.start(self.request())
        row = self.manager.poll()[0]
        self.assert_snapshot_consistent(row, 'spawn_failed')
        self.assertEqual(row['sequence'], 2)
        self.assertIn('spawn failed', json.loads(row['snapshot'])['result']['error'])
        self.assertEqual(self.manager.poll()[0]['snapshot'], row['snapshot'])

    def test_progress_sequence_survives_recorder_restart_and_throttles(self):
        job = self.insert_attempt(os.getpid())
        with self.store.transaction() as db:
            attempt = db.execute('SELECT current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0]
        now = [10.0]
        recorder = _ProgressRecorder(self.store, job, attempt, lambda: now[0])
        event = {'schema': 'mdma.progress-event', 'version': 1, 'job_id': job,
                 'sequence': 0, 'phase': 'copying', 'outcome': None, 'issues': [],
                 'total_bytes': None, 'transferred_bytes': 1, 'verified_bytes': 0}
        recorder(event)
        recorder(dict(event, transferred_bytes=2))
        row = self.manager.reconcile()[0]
        self.assertEqual(row['sequence'], 1)
        self.assertEqual(row['phase'], 'copying')
        self.assertIsNone(json.loads(row['snapshot'])['total_bytes'])
        now[0] += .25
        recorder(dict(event, transferred_bytes=3))
        recorder(dict(event, phase='verification', issues=['problem']))
        restarted = _ProgressRecorder(self.store, job, attempt, lambda: now[0])
        restarted(dict(event, phase='completed', outcome='completed'))
        row = self.manager.reconcile()[0]
        self.assertEqual(row['sequence'], 4)
        self.assertEqual(json.loads(row['snapshot'])['sequence'], 4)
        self.assertEqual(row['phase'], 'finalizing')
        self.assertIsNone(json.loads(row['snapshot'])['outcome'])

    def test_spawn_worker_exposes_pipe_and_journal(self):
        job = self.manager.start(self.request())
        descriptors = self.manager.reader_fds()
        self.assertEqual(len(descriptors), 1)
        child = next(iter(self.manager._children.values()))
        self.assertEqual(child.wait(timeout=10), 0)
        self.manager.drain_events(descriptors[0])
        self.assertEqual(self.manager.reader_fds(), ())
        events = self.manager.list_events_since(job)
        self.assertEqual(events[0]['phase'], 'prepared')
        self.assertIn('running', [event['phase'] for event in events])
        self.assertEqual([e['sequence'] for e in events], list(range(1, len(events) + 1)))

    def test_subprocess_event_wakeup_and_replay_after_pipe_loss(self):
        job = self.insert_attempt(os.getpid())
        with self.store.transaction() as db:
            attempt = db.execute('SELECT current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0]
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.manager._readers[read_fd] = attempt
        code = """from mdma.state import StateStore
from mdma.service_workers import _ProgressRecorder
import sys
r = _ProgressRecorder(StateStore(sys.argv[1]), sys.argv[2], sys.argv[3], wake_fd=int(sys.argv[4]))
for phase in ('scanning', 'copying'):
    r({'schema':'mdma.progress-event', 'version':1, 'job_id':sys.argv[2], 'phase':phase, 'outcome':None, 'issues':[]})
"""
        child = subprocess.Popen([sys.executable, '-c', code, str(self.store.path), job, attempt, str(write_fd)], pass_fds=(write_fd,))
        os.close(write_fd)
        self.assertEqual(child.wait(timeout=10), 0)
        self.manager.drain_events(read_fd)
        events = self.manager.list_events_since(job)
        self.assertEqual([e['phase'] for e in events], ['scanning', 'copying'])
        self.assertEqual([e['sequence'] for e in events], [1, 2])
        self.assertEqual(ServiceWorkerManager(self.store).list_events_since(job, 1), events[1:])
        self.assertEqual(self.manager.list_events_since(job, 2), [])

    def test_subprocess_never_blocks_on_full_or_closed_pipe(self):
        job = self.insert_attempt(os.getpid())
        with self.store.transaction() as db:
            attempt = db.execute('SELECT current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0]
        code = """from mdma.state import StateStore
from mdma.service_workers import _ProgressRecorder, _wake
import sys
fd=int(sys.argv[4])
for i in range(100000): _wake(fd)
r=_ProgressRecorder(StateStore(sys.argv[1]), sys.argv[2], sys.argv[3], wake_fd=fd)
r({'phase':'error', 'outcome':'failed', 'issues':['failure']})
"""
        for closed in (False, True):
            read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
            if closed:
                os.close(read_fd)
            child = subprocess.Popen([sys.executable, '-c', code, str(self.store.path), job, attempt, str(write_fd)], pass_fds=(write_fd,))
            os.close(write_fd)
            try:
                self.assertEqual(child.wait(timeout=10), 0)
            finally:
                if not closed:
                    os.close(read_fd)
        self.assertEqual([e['sequence'] for e in self.manager.list_events_since(job)], [1, 2])

    def test_reconciliation_transitions_publish_authoritative_snapshots(self):
        job = self.insert_attempt(os.getpid())
        with self.store.transaction() as db:
            attempt = db.execute('SELECT current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0]
        recorder = _ProgressRecorder(self.store, job, attempt)
        recorder({'phase': 'copying', 'outcome': None, 'issues': [], 'transferred_bytes': 12})
        for identity, claim_free, expected in [('dead', False, 'ownership_pending'),
                                               ('unknown', False, 'identity_unknown'),
                                               ('live', False, 'running'),
                                               ('dead', True, 'interrupted')]:
            with self.subTest(expected=expected), \
                 patch('mdma.service_workers._identity_state', return_value=identity), \
                 patch('mdma.service_workers._claim_free', return_value=claim_free):
                with self.store.transaction() as db:
                    db.execute("UPDATE worker_attempts SET lifecycle='running' WHERE attempt_id=?", (attempt,))
                    sequence = db.execute('SELECT sequence FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0]
                row = self.manager.poll()[0]
                snapshot = json.loads(row['snapshot'])
                self.assertEqual(row['sequence'], sequence + 1)
                self.assertEqual((snapshot['phase'], snapshot['outcome'], snapshot['sequence']),
                                 (row['phase'], row['outcome'], row['sequence']))
                self.assertEqual(row['outcome'], expected)
                self.assertEqual(snapshot['transferred_bytes'], 12)
                refreshed = ServiceWorkerManager(self.store).poll()[0]
                self.assertEqual(refreshed['sequence'], row['sequence'])
                self.assertEqual(json.loads(refreshed['snapshot']), snapshot)

    def test_dead_identity_refreshes_snapshot_after_missed_progress(self):
        job = self.insert_attempt(os.getpid())
        with self.store.transaction() as db:
            attempt = db.execute('SELECT current_attempt FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0]
        _ProgressRecorder(self.store, job, attempt)({'phase': 'copying', 'outcome': None,
                                                    'issues': [], 'transferred_bytes': 5})
        with self.store.transaction() as db:
            db.execute('UPDATE worker_attempts SET start_ticks=start_ticks+1 WHERE attempt_id=?', (attempt,))
        row = self.manager.poll()[0]
        event = json.loads(row['snapshot'])
        self.assertEqual((row['phase'], row['outcome'], row['sequence']), ('interrupted', 'interrupted', 2))
        self.assertEqual((event['phase'], event['outcome'], event['sequence']), ('interrupted', 'interrupted', 2))
        self.assertEqual(ServiceWorkerManager(self.store).poll()[0]['snapshot'], row['snapshot'])

    def test_worker_reports_transport_wait_without_hidden_retry_and_can_resume(self):
        fixture = os.path.join(self.root, 'fixture')
        os.mkdir(fixture)
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write('''from types import SimpleNamespace
import os
import mdma.removable
from mdma.ssh_target import SshConnectionError
class FakeUDisks:
 def select(self, path):
  return SimpleNamespace(object_path=path, device_number=int(os.environ['TEST_DEVICE']), media_generation=(), uuid='uuid', reader='reader', reader_serial='serial')
 def source(self, path):
  raise SshConnectionError('transport unavailable: secret-test-token')
mdma.removable.UDisks = FakeUDisks
''')
        env = {'PYTHONPATH': fixture + os.pathsep + os.path.abspath('src'),
               'TEST_DEVICE': str(self.number)}
        with patch.dict(os.environ, env):
            job = self.manager.start(self.request())
            def await_waiting():
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    row = self.manager.poll()[0]
                    if row['outcome'] == 'waiting':
                        return row
                    time.sleep(.02)
                self.fail('worker did not enter waiting')
            row = await_waiting()
            for child in list(self.manager._children.values()):
                child.wait(timeout=5)
            stopped = self.manager.poll()[0]
            self.assertIn(stopped['sequence'], (row['sequence'], row['sequence'] + 1))
            event = json.loads(row['snapshot'])
            self.assertEqual(event['result']['error']['code'], 'ssh_connection_unavailable')
            self.assertNotIn('secret-test-token', row['snapshot'])
            self.assertEqual(event['sequence'], row['sequence'])
            restarted = ServiceWorkerManager(self.store)
            self.assertEqual(restarted.poll()[0]['outcome'], 'waiting')
            self.assertEqual(restarted.poll()[0]['sequence'], stopped['sequence'])
            self.manager.resume(job)
            resumed = await_waiting()
            self.assertGreater(resumed['sequence'], row['sequence'])
            for child in list(self.manager._children.values()):
                child.wait(timeout=5)
            self.manager.poll()

    def test_observed_exit_before_registration_is_durable_and_resumable(self):
        def spawn(manager, job, attempt):
            child = subprocess.Popen([sys.executable, '-c', 'pass'])
            self.children.append(child)
            manager._children[attempt] = child
            child.wait(timeout=5)

        with patch.object(ServiceWorkerManager, '_spawn', spawn):
            job = self.manager.start(self.request())
        self.assertEqual(self.manager.reconcile()[0]['outcome'], 'interrupted')
        restarted = ServiceWorkerManager(self.store)
        self.assertEqual(restarted.reconcile()[0]['outcome'], 'interrupted')
        with patch.object(ServiceWorkerManager, '_spawn'):
            self.assertEqual(restarted.resume(job), job)

    def test_scheduler_restart_does_not_replace_same_incomplete_medium(self):
        from mdma.config import AutomationProfile
        from mdma.removable import Filesystem
        from mdma.service_scheduler import DiscoveryScheduler

        def device(number, name):
            return Filesystem('/block/' + name, '/drive/' + name, name,
                              '/dev/' + name, number, name, '', (1, 2), ())

        first = device(self.number + 1, 'first')
        medium = device(self.number, 'second')
        devices = [first, medium]
        profiles = [AutomationProfile('first', 'first', '', False),
                    AutomationProfile('second', 'second', '', False)]
        scheduler = DiscoveryScheduler(lambda: devices, lambda: profiles, concurrency=2)
        scheduler.changed(0)
        scheduler.poll(1)
        _, item = scheduler.take_ready()
        self.assertEqual(item.generation, 2)
        with patch('mdma.service_workers.subprocess.Popen', side_effect=OSError('failed')):
            with self.assertRaises(OSError):
                self.manager.start(item)
        devices = [medium]
        restarted = DiscoveryScheduler(lambda: devices, lambda: profiles)
        restarted.changed(0)
        restarted.poll(1)
        item, = restarted.take_ready()
        self.assertEqual(item.generation, 1)
        with self.assertRaisesRegex(ValueError, 'explicit resume'):
            ServiceWorkerManager(self.store).start(item)

    def test_restart_keeps_live_process_and_requires_explicit_resume(self):
        child = self.process("import time; print('ready', flush=True); time.sleep(60)")
        job = self.insert_attempt(child.pid)
        restarted = ServiceWorkerManager(self.store)
        self.assertEqual(restarted.reconcile()[0]['outcome'], 'running')
        with self.assertRaises(SourceBusyError):
            restarted.start(self.request())
        child.terminate()
        child.wait(timeout=5)
        self.assertEqual(restarted.poll()[0]['outcome'], 'interrupted')
        self.assertEqual(restarted.poll()[0]['outcome'], 'interrupted')
        with self.assertRaises(ValueError):
            restarted.start(self.request())
        with patch('mdma.service_workers.subprocess.Popen') as spawn:
            spawn.return_value.poll.return_value = None
            self.assertEqual(restarted.resume(job), job)

    def test_claim_holder_survives_supervisor_process(self):
        code = ("import os, time; from mdma.source_claim import claim_device; "
                f"c=claim_device({self.number}).acquire(); p=os.fork(); "
                "(print(os.getpid(),flush=True),time.sleep(60)) if p==0 else os._exit(0)")
        parent = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True)
        self.children.append(parent)
        self.orphans.append(int(parent.stdout.readline().strip()))
        job = self.insert_attempt(parent.pid)
        parent.wait(timeout=5)
        restarted = ServiceWorkerManager(self.store)
        self.assertEqual(restarted.reconcile()[0]['outcome'], 'ownership_pending')
        with self.assertRaises(SourceBusyError):
            restarted.start(self.request())
        with self.assertRaises(ValueError):
            restarted.resume(job)
        # The orphan exits independently; identify it through the pipe holder.
        # Closing the pipe does not release its inherited claim.
        parent.stdout.close()
        os.kill(self.orphans[-1], signal.SIGTERM)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            state = restarted.poll()[0]['outcome']
            if state == 'interrupted':
                break
            time.sleep(0.05)
        self.assertEqual(state, 'interrupted')
        with self.assertRaises(ValueError):
            restarted.start(self.request())
        with patch('mdma.service_workers.subprocess.Popen') as spawn:
            spawn.return_value.poll.return_value = None
            self.assertEqual(restarted.resume(job), job)

    def test_cancel_remains_pending_until_process_and_inherited_claim_exit(self):
        code = ("import os, time; from mdma.source_claim import claim_device; "
                f"c=claim_device({self.number}).acquire(); p=os.fork(); "
                "(print(os.getpid(),flush=True),time.sleep(60)) if p==0 else time.sleep(60)")
        child = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True)
        self.children.append(child)
        descendant = int(child.stdout.readline().strip())
        self.orphans.append(descendant)
        job = self.insert_attempt(child.pid)
        self.assertEqual(self.manager.cancel(job)['outcome'], 'cancellation_pending')
        restarted = ServiceWorkerManager(self.store)
        self.assertEqual(restarted.poll()[0]['outcome'], 'cancellation_pending')
        child.terminate()
        child.wait(timeout=5)
        self.assertEqual(restarted.poll()[0]['outcome'], 'cancellation_pending')
        with self.assertRaises(SourceBusyError):
            restarted.start(self.request())
        os.kill(descendant, signal.SIGTERM)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = restarted.poll()[0]
            if result['outcome'] == 'cancelled':
                break
            time.sleep(.05)
        self.assertEqual(result['outcome'], 'cancelled')
        self.assertEqual(json.loads(result['snapshot'])['sequence'], result['sequence'])

    def test_real_worker_observes_cancel_after_blocked_source_returns(self):
        fixture = self.path('cancel-fixture')
        os.mkdir(fixture)
        ready, release = self.path('cancel-ready'), self.path('cancel-release')
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write('''import os, time\nfrom types import SimpleNamespace\nimport mdma.removable\nclass FakeUDisks:\n def select(self, path):\n  return SimpleNamespace(object_path=path, device_number=int(os.environ["FIXTURE_DEV"]), media_generation=(), uuid="uuid", reader="reader", reader_serial="serial")\n def source(self, path):\n  open(os.environ["FIXTURE_READY"], "w").close()\n  while not os.path.exists(os.environ["FIXTURE_RELEASE"]): time.sleep(.02)\n  raise RuntimeError("source returned after cancellation")\nmdma.removable.UDisks = FakeUDisks\n''')
        env = {'PYTHONPATH': fixture + os.pathsep + os.path.abspath('src'),
               'FIXTURE_DEV': str(self.number), 'FIXTURE_READY': ready,
               'FIXTURE_RELEASE': release}
        with patch.dict(os.environ, env):
            job = self.manager.start(self.request())
            deadline = time.monotonic() + 10
            while not os.path.exists(ready) and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(os.path.exists(ready))
            self.assertEqual(self.manager.cancel(job)['outcome'], 'cancellation_pending')
            self.assertEqual(ServiceWorkerManager(self.store).poll()[0]['outcome'], 'cancellation_pending')
            open(release, 'w').close()
            while time.monotonic() < deadline:
                result = self.manager.poll()[0]
                if result['outcome'] == 'cancelled':
                    break
                time.sleep(.02)
            self.assertEqual(result['outcome'], 'cancelled')

    def test_reused_pid_and_prepared_unknown_are_conservative(self):
        ident = _identity(os.getpid())
        self.assertEqual(_identity_state(ident[0], os.getpid(), ident[1] + 1), 'dead')
        self.assertEqual(_identity_state(None, None, None), 'unknown')
        self.assertEqual(_identity_state('different-boot', os.getpid(), ident[1]), 'dead')
        with patch('mdma.service_workers._identity', return_value=None):
            self.assertEqual(_identity_state(ident[0], os.getpid(), ident[1]), 'unknown')
        job = self.insert_attempt(os.getpid())
        with self.store.transaction() as db:
            db.execute('UPDATE worker_attempts SET start_ticks=start_ticks+1 WHERE job_id=?', (job,))
        self.assertEqual(self.manager.reconcile()[0]['outcome'], 'interrupted')
        with self.assertRaises(ValueError):
            self.manager.start(self.request())

    def test_supervisor_crash_before_spawn_keeps_prepared_attempt(self):
        script = ("import json,os,sys; from mdma.service_workers import ServiceWorkerManager; "
                  "from mdma.state import StateStore; "
                  "ServiceWorkerManager._spawn=lambda *args: os._exit(17); "
                  "ServiceWorkerManager(StateStore(sys.argv[1])).start(json.loads(sys.argv[2]))")
        result = subprocess.run([sys.executable, '-c', script, str(self.store.path),
                                 json.dumps(self.request())], timeout=10)
        self.assertEqual(result.returncode, 17)
        self.assert_unregistered_attempt_blocked()

    def test_supervisor_crash_after_spawn_before_registration(self):
        pid_file = self.path('unregistered-pid')
        fixture = self.path('unregistered-fixture')
        os.mkdir(fixture)
        ready = self.path('unregistered-ready')
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write("""import builtins, os, time
original_open = builtins.open
def blocked_open(path, *args, **kwargs):
 if path == '/proc/sys/kernel/random/boot_id':
  original_open(os.environ['FIXTURE_READY'], 'w').close()
  time.sleep(60)
 return original_open(path, *args, **kwargs)
builtins.open = blocked_open
""")
        script = '''import json, os, subprocess, sys, time
from mdma.service_workers import ServiceWorkerManager
from mdma.state import StateStore
def spawn(self, job, attempt):
    env = dict(os.environ, PYTHONPATH=sys.argv[4], FIXTURE_READY=sys.argv[5])
    child = subprocess.Popen([sys.executable, '-m', 'mdma.service_workers',
                              str(self.store.path), job, attempt], env=env,
                             start_new_session=True, close_fds=True)
    with open(sys.argv[3], 'w') as f:
        f.write(str(child.pid))
    deadline = time.monotonic() + 10
    while not os.path.exists(sys.argv[5]) and time.monotonic() < deadline:
        time.sleep(0.01)
    os._exit(18 if os.path.exists(sys.argv[5]) else 19)
ServiceWorkerManager._spawn = spawn
ServiceWorkerManager(StateStore(sys.argv[1])).start(json.loads(sys.argv[2]))
'''
        result = subprocess.run([sys.executable, '-c', script, str(self.store.path),
                                 json.dumps(self.request()), pid_file,
                                 fixture + os.pathsep + os.path.abspath('src'), ready], timeout=15)
        self.assertEqual(result.returncode, 18)
        with open(pid_file, encoding='ascii') as f:
            self.orphans.append(int(f.read()))
        self.assert_unregistered_attempt_blocked()

    def assert_unregistered_attempt_blocked(self):
        restarted = ServiceWorkerManager(self.store)
        rows = restarted.reconcile()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['outcome'], 'identity_unknown')
        with self.assertRaises(SourceBusyError):
            restarted.start(self.request())
        with self.assertRaises(ValueError):
            restarted.resume(rows[0]['job_id'])

    def test_unregistered_attempt_is_never_replaced(self):
        with patch('mdma.service_workers.subprocess.Popen') as spawn:
            spawn.return_value.poll.return_value = None
            job = self.manager.start(self.request())
        restarted = ServiceWorkerManager(self.store)
        self.assertEqual(restarted.reconcile()[0]['outcome'], 'identity_unknown')
        with self.assertRaises(SourceBusyError):
            restarted.start(self.request())
        with self.assertRaises(ValueError):
            restarted.resume(job)

    def test_real_worker_runs_core_and_resumes_saved_configuration(self):
        from mdma.local_target import initialize_local_target
        target = self.path('target')
        os.mkdir(target)
        with patch('mdma.targets.filesystem_type', return_value='ext4'):
            initialize_local_target(target)
        source = self.make_source({'DCIM/DSC0001.ARW': b'actual media bytes'})
        config = self.write_config(self.local_profile(target))
        fixture = self.path('fixture')
        os.mkdir(fixture)
        # An isolated process uses a fake UDisks adapter; planning, claiming,
        # journal operations and the local core import remain real.
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write('''import os\nfrom types import SimpleNamespace\nimport mdma.removable, mdma.targets, mdma.state\nmdma.targets.filesystem_type = lambda path: "ext4"\nmdma.state.filesystem_type = lambda path: "ext4"\nclass FakeUDisks:\n def select(self, path):\n  return SimpleNamespace(object_path=path, device_number=os.stat(os.environ["FIXTURE_SOURCE"]).st_dev, media_generation=(), uuid="uuid", reader="reader", reader_serial="serial")\n def source(self, path):\n  return self.select(path), os.environ["FIXTURE_SOURCE"], False\n def observation(self, device, root, created):\n  return {"object_path": device.object_path, "device_number": device.device_number, "source_root": root}\n def guard(self, observation):\n  return lambda: None\nmdma.removable.UDisks = FakeUDisks\n''')
        request = self.request()
        request.update(profile='test', config_path=config)
        with open(os.path.join(fixture, 'sitecustomize.py'), 'a', encoding='utf8') as f:
            f.write('''\nimport time, mdma.jobs\n_original_confirm = mdma.jobs.confirm_group\ndef _blocked_confirm(*args, **kwargs):\n marker = os.environ["FIXTURE_RECEIPT_MARKER"]\n if not os.path.exists(marker + ".done"):\n  open(marker, "w").close()\n  while not os.path.exists(marker + ".release"):\n   time.sleep(0.02)\n  open(marker + ".done", "w").close()\n return _original_confirm(*args, **kwargs)\nmdma.jobs.confirm_group = _blocked_confirm\n''')
        marker = self.path('receipt-pending')
        with patch.dict(os.environ, {'PYTHONPATH': fixture + os.pathsep + os.path.abspath('src'), 'FIXTURE_SOURCE': source, 'FIXTURE_RECEIPT_MARKER': marker}):
            job = self.manager.start(request)
            deadline = time.monotonic() + 20
            while not os.path.exists(marker) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(os.path.exists(marker), 'worker did not reach receipt barrier')
            with self.store.transaction() as db:
                pending = json.loads(db.execute('SELECT snapshot FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0])
            self.assertEqual(pending['phase'], 'finalizing')
            self.assertIsNone(pending['outcome'])
            self.assertEqual(pending['transferred_bytes'], pending['total_bytes'])
            open(marker + '.release', 'w').close()
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                state = self.manager.poll()[0]
                if state['outcome'] not in ('prepared', 'running', 'identity_unknown'):
                    break
                time.sleep(0.05)
            self.assertEqual(state['outcome'], 'completed', state)
            self.assertEqual(state['core_job_id'], job)
            from mdma.targets import LocalTargetBackend
            self.assertTrue(LocalTargetBackend(target).read_receipts(job))
            with open(os.path.join(source, 'DCIM/DSC0001.ARW'), 'rb') as media:
                self.assertEqual(media.read(), b'actual media bytes')
            first_sequence = state['sequence']
            self.assertGreater(first_sequence, 1)
            # A resumed job must not re-read the profile configuration.
            os.unlink(config)
            with self.store.transaction() as db:
                db.execute("UPDATE service_jobs SET outcome='interrupted' WHERE job_id=?", (job,))
            self.assertEqual(self.manager.resume(job), job)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                state = self.manager.poll()[0]
                if state['outcome'] not in ('prepared', 'running', 'identity_unknown'):
                    break
                time.sleep(0.05)
            self.assertEqual(state['outcome'], 'completed', state)
            self.assertGreater(state['sequence'], first_sequence)
            with self.store.transaction() as db:
                inventory, binding = db.execute('SELECT inventory_fingerprint,configuration_fingerprint FROM service_jobs WHERE job_id=?', (job,)).fetchone()
            self.assertTrue(inventory)
            self.assertTrue(binding)

    def ssh_worker_fixture(self, identity=True, barriers=False):
        from tests.ssh_fixture import TemporarySshServer, SshServerUnavailable
        from mdma.ssh_target import SshTargetProfile, initialize_ssh_target
        try:
            context = TemporarySshServer()
            server = context.__enter__()
        except SshServerUnavailable as exc:
            self.skipTest(str(exc))
        self.addCleanup(context.__exit__, None, None, None)
        profile = SshTargetProfile.from_values(server.host, server.root,
                                               user=server.user, port=server.port)
        initialize_ssh_target(profile, extra_options=server.options())
        server.write_client_config('mdma-worker')
        if not identity:
            with open(os.path.join(server.home, '.ssh', 'config'), 'w', encoding='utf8') as f:
                f.write(f"Host mdma-worker\n HostName {server.host}\n Port {server.port}\n"
                        f" User {server.user}\n IdentityFile /nonexistent/mdma-test-key\n"
                        f" IdentitiesOnly yes\n UserKnownHostsFile {server.known_hosts}\n"
                        " GlobalKnownHostsFile /dev/null\n")
        source = self.make_source({'DCIM/A.JPG': b'actual remote hash bytes'})
        config = self.write_config('version = 1\n[profiles.test.target]\nkind = "ssh"\n'
                                   f'root = "{server.root}"\nhost = "mdma-worker"\n'
                                   f'port = {server.port}\n')
        fixture = self.path('ssh-worker-fixture')
        os.mkdir(fixture)
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write('''import os, time
from types import SimpleNamespace
import mdma.removable, mdma.ssh_target, mdma.jobs
_real_statvfs = os.statvfs
def statvfs(path):
 result = _real_statvfs(path)
 return SimpleNamespace(f_flag=result.f_flag | os.ST_RDONLY) if os.fsdecode(path) == os.environ["FIXTURE_SOURCE"] else result
os.statvfs = statvfs
class FakeUDisks:
 def select(self, path):
  return SimpleNamespace(object_path=path, device_number=os.stat(os.environ["FIXTURE_SOURCE"]).st_dev, media_generation=(), uuid="uuid", reader="reader", reader_serial="serial")
 def source(self, path): return self.select(path), os.environ["FIXTURE_SOURCE"], False
 def observation(self, device, root, created): return {"object_path": device.object_path, "device_number": device.device_number, "source_root": root}
 def guard(self, observation): return lambda: None
mdma.removable.UDisks = FakeUDisks
_original_hash = mdma.ssh_target.SshTargetBackend.hash
def blocked_hash(self, *args, **kwargs):
 marker = os.environ.get("HASH_MARKER")
 if marker and not os.path.exists(marker + ".done"):
  open(marker, "w").close()
  while not os.path.exists(marker + ".release"): time.sleep(.02)
  open(marker + ".done", "w").close()
 final = os.environ.get("FINAL_HASH_MARKER")
 if final and os.path.exists(os.environ["RECEIPT_MARKER"] + ".done") and not os.path.exists(final + ".done"):
  open(final, "w").close()
  while not os.path.exists(final + ".release"): time.sleep(.02)
  open(final + ".done", "w").close()
 return _original_hash(self, *args, **kwargs)
mdma.ssh_target.SshTargetBackend.hash = blocked_hash
_original_confirm = mdma.jobs.confirm_group
def blocked_confirm(*args, **kwargs):
 marker = os.environ.get("RECEIPT_MARKER")
 if marker:
  open(marker, "w").close()
  while not os.path.exists(marker + ".release"): time.sleep(.02)
 result = _original_confirm(*args, **kwargs)
 if marker: open(marker + ".done", "w").close()
 return result
mdma.jobs.confirm_group = blocked_confirm
''')
        bindir = self.path('ssh-bin')
        os.mkdir(bindir)
        import shutil
        wrapper = os.path.join(bindir, 'ssh')
        with open(wrapper, 'w', encoding='utf8') as f:
            f.write(f'#!/bin/sh\nexec {shutil.which("ssh")} -F {server.home}/.ssh/config "$@"\n')
        os.chmod(wrapper, 0o755)
        env = {'PYTHONPATH': fixture + os.pathsep + os.path.abspath('src'),
               'FIXTURE_SOURCE': source, 'PATH': bindir + os.pathsep + os.environ['PATH'],
               'HOME': server.home, 'SSH_AUTH_SOCK': ''}
        if barriers:
            env.update(HASH_MARKER=self.path('hash-pending'), RECEIPT_MARKER=self.path('receipt-pending'),
                       FINAL_HASH_MARKER=self.path('final-hash-pending'))
            for marker in (env['HASH_MARKER'], env['RECEIPT_MARKER'], env['FINAL_HASH_MARKER']):
                self.addCleanup(lambda p=marker: open(p + '.release', 'a').close())
        request = self.request()
        request.update(profile='test', config_path=config)
        return request, env

    def wait_for_worker(self, predicate, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rows = self.manager.poll()
            if predicate(rows):
                return rows
            time.sleep(.03)
        self.fail('worker did not reach expected state: ' + repr(rows))

    def test_real_ssh_hash_and_receipt_keep_truthful_progress(self):
        request, env = self.ssh_worker_fixture(barriers=True)
        with patch.dict(os.environ, env):
            job = self.manager.start(request)
            self.wait_for_worker(lambda rows: os.path.exists(env['HASH_MARKER']))
            row = self.manager.poll()[0]
            event = json.loads(row['snapshot'])
            self.assertEqual(event['phase'], 'target_verification')
            self.assertIsNone(event['phase_bytes_completed'])
            self.assertIsNone(event['phase_bytes_total'])
            self.assertIsNone(event['outcome'])
            self.assertEqual(event['verified_bytes'], 0)
            recovered = ServiceWorkerManager(self.store).poll()[0]
            self.assertEqual(recovered['sequence'], row['sequence'])
            self.assertEqual(json.loads(recovered['snapshot']), event)
            open(env['HASH_MARKER'] + '.release', 'w').close()
            self.wait_for_worker(lambda rows: os.path.exists(env['RECEIPT_MARKER']))
            event = json.loads(self.manager.poll()[0]['snapshot'])
            self.assertEqual(event['phase'], 'finalizing')
            self.assertEqual(event['transferred_bytes'], event['total_bytes'])
            self.assertIsNone(event['outcome'])
            open(env['RECEIPT_MARKER'] + '.release', 'w').close()
            self.wait_for_worker(lambda rows: os.path.exists(env['FINAL_HASH_MARKER']))
            row = ServiceWorkerManager(self.store).poll()[0]
            event = json.loads(row['snapshot'])
            self.assertEqual(event['phase'], 'target_verification')
            self.assertIsNone(event['phase_bytes_completed'])
            self.assertIsNone(event['phase_bytes_total'])
            self.assertIsNone(event['outcome'])
            self.assertEqual(event['verified_bytes'], event['total_bytes'])
            open(env['FINAL_HASH_MARKER'] + '.release', 'w').close()
            rows = self.wait_for_worker(lambda rows: rows[0]['outcome'] == 'completed')
            self.assertEqual(rows[0]['job_id'], job)
            self.assertGreater(rows[0]['sequence'], row['sequence'])

    def test_real_ssh_missing_identity_waits_and_control_remains_responsive(self):
        request, env = self.ssh_worker_fixture(identity=False)
        with patch.dict(os.environ, env):
            self.manager.start(request)
            started = time.monotonic()
            rows = self.wait_for_worker(lambda rows: rows[0]['outcome'] == 'waiting', timeout=15)
            self.assertLess(time.monotonic() - started, 15)
            error = json.loads(rows[0]['snapshot'])['result']['error']
            self.assertEqual(error['code'], 'ssh_connection_unavailable')
            self.assertIn('authentication', error['message'])
            self.assertNotIn('/nonexistent/', rows[0]['snapshot'])
            from mdma.service_dbus import job_snapshot
            projected = job_snapshot(rows[0])
            self.assertEqual(projected['outcome'], 'waiting')
            self.assertEqual(projected['backend_errors'][0]['code'], 'ssh_connection_unavailable')
            self.assertTrue(projected['backend_errors'][0]['retryable'])
            self.assertNotIn('/nonexistent/', json.dumps(projected))
            self.assertEqual(ServiceWorkerManager(self.store).poll()[0]['outcome'], 'waiting')

    def test_real_worker_outlives_manager_process_with_claim(self):
        fixture = self.path('blocked-fixture')
        os.mkdir(fixture)
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write('''import os, time\nfrom types import SimpleNamespace\nimport mdma.removable\nclass FakeUDisks:\n def select(self, path):\n  return SimpleNamespace(object_path=path, device_number=int(os.environ["FIXTURE_DEV"]), media_generation=(), uuid="uuid", reader="reader", reader_serial="serial")\n def source(self, path):\n  open(os.environ["FIXTURE_READY"], "w").close()\n  time.sleep(60)\nmdma.removable.UDisks = FakeUDisks\n''')
        ready = self.path('worker-ready')
        request = json.dumps(self.request())
        env = dict(os.environ, PYTHONPATH=fixture + os.pathsep + os.path.abspath('src'),
                   FIXTURE_DEV=str(self.number), FIXTURE_READY=ready)
        script = ('import json,sys; from mdma.service_workers import ServiceWorkerManager; '
                  'from mdma.state import StateStore; '
                  'print(ServiceWorkerManager(StateStore(sys.argv[1])).start(json.loads(sys.argv[2])),flush=True)')
        supervisor = subprocess.run([sys.executable, '-c', script, str(self.store.path), request],
                                    env=env, capture_output=True, text=True, timeout=10, check=True)
        job = supervisor.stdout.strip()
        deadline = time.monotonic() + 10
        while not os.path.exists(ready) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(ready))
        with self.store.transaction() as db:
            pid = db.execute('SELECT pid FROM worker_attempts WHERE job_id=?', (job,)).fetchone()[0]
        self.orphans.append(pid)
        restarted = ServiceWorkerManager(self.store)
        self.assertEqual(restarted.reconcile()[0]['outcome'], 'running')
        with self.assertRaises(SourceBusyError):
            restarted.start(self.request())
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            state = restarted.poll()[0]['outcome']
            if state == 'interrupted':
                break
            time.sleep(0.05)
        self.assertEqual(state, 'interrupted')
        self.assertEqual(restarted.poll()[0]['outcome'], 'interrupted')

class InventoryFingerprintCase(BaseCase):
    def test_same_metadata_with_changed_bytes_and_incomplete_inventory(self):
        from types import SimpleNamespace
        from mdma.service_workers import _inventory_fingerprint
        import hashlib
        path = os.path.join(self.root, 'photo.jpg')
        with open(path, 'wb') as stream:
            stream.write(b'abcd')
        st = os.stat(path)
        entry = SimpleNamespace(rel_path=b'photo.jpg', classification='media',
                                size=st.st_size, mtime_ns=st.st_mtime_ns,
                                mode=st.st_mode, sha256=hashlib.sha256(b'abcd').hexdigest())
        plan = SimpleNamespace(complete=True, entries=[entry])
        first = _inventory_fingerprint(plan, self.root)
        with open(path, 'wb') as stream:
            stream.write(b'efgh')
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        entry.sha256 = hashlib.sha256(b'efgh').hexdigest()
        self.assertNotEqual(first, _inventory_fingerprint(plan, self.root))
        plan.complete = False
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            _inventory_fingerprint(plan, self.root)

    def test_configuration_and_target_are_bound_separately(self):
        from mdma.service_workers import _configuration_fingerprint
        first = {'configuration': {'rules': {'exclude_globs': []}}, 'target_uuid': 'one'}
        changed = {'configuration': {'rules': {'exclude_globs': ['*.jpg']}}, 'target_uuid': 'one'}
        other_target = {'configuration': first['configuration'], 'target_uuid': 'two'}
        self.assertNotEqual(_configuration_fingerprint(first), _configuration_fingerprint(changed))
        self.assertNotEqual(_configuration_fingerprint(first), _configuration_fingerprint(other_target))
