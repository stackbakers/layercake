import os
import json
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from mdma.config import AutomationProfile
from mdma.removable import Filesystem
from mdma.service_controller import ServiceConfig, ServiceController
from mdma.service_workers import _identity
from mdma.source_claim import claim_device, device_claim_key
from mdma.state import StateStore
from tests.helpers import BaseCase


class ControllerTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.store = StateStore(self.path('state/db'))
        self.now = 0.0
        self.devices = []
        self.profiles = [AutomationProfile('camera', 'uuid', '', False)]
        self.profile_patch = patch('mdma.service_controller.load_automation_profiles',
                                   side_effect=lambda _: self.profiles)
        self.profile_patch.start()
        self.addCleanup(self.profile_patch.stop)
        self.runtime = self.path('runtime')
        os.mkdir(self.runtime, 0o700)
        self.env = patch.dict(os.environ, {'XDG_RUNTIME_DIR': self.runtime})
        self.env.start()
        self.addCleanup(self.env.stop)

    def device(self, uuid='uuid', number=None):
        return Filesystem('/block/a', '/drive/a', 'serial', '/dev/a',
                          number or os.stat(self.root).st_dev, uuid, '', (), ())

    def controller(self, concurrency=1):
        return ServiceController(ServiceConfig(concurrency=concurrency), self.store,
                                 self, lambda: self.now, devices=self.devices_snapshot)

    def devices_snapshot(self):
        return list(self.devices)

    # UDisks adapter interface
    def devices(self):
        return self.devices_snapshot()

    def test_startup_ambiguity_unknown_and_burst(self):
        # Use a separate adapter because the fixture stores a mutable device list.
        adapter = type('Adapter', (), {'devices': lambda _: list(self.devices)})()
        controller = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)
        self.devices = [self.device('unknown')]
        controller.startup()
        self.assertEqual(controller.snapshots(), [])
        self.devices = [self.device()]
        self.profiles.append(AutomationProfile('duplicate', 'uuid', '', False))
        controller.changed()
        self.now = .4
        controller.changed()
        self.now = .8
        controller.tick()
        self.assertFalse(controller.scheduler.errors)
        self.now = .9
        controller.tick()
        self.assertTrue(controller.scheduler.errors)
        self.assertEqual(controller.snapshots(), [])

    def test_completed_observation_is_not_restarted_after_controller_restart(self):
        self.devices = [self.device()]
        adapter = type('Adapter', (), {'devices': lambda _: list(self.devices)})()
        controller = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)

        def exited_worker(manager, job, attempt):
            child = subprocess.Popen([sys.executable, '-c', 'pass'])
            child.wait(timeout=5)
            manager._children[attempt] = child

        with patch('mdma.service_workers.ServiceWorkerManager._spawn', exited_worker):
            rows = controller.startup()
        job = rows[0]['job_id']
        with self.store.transaction() as db:
            db.execute("UPDATE service_jobs SET outcome='completed',phase='completed' WHERE job_id=?", (job,))
        restarted = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)
        self.assertEqual([row['job_id'] for row in restarted.startup()], [job])
        self.now += 1
        restarted.changed()
        self.now += .5
        self.assertEqual([row['job_id'] for row in restarted.tick()], [job])

    def test_confirmed_restart_and_event_burst_schedule_one_recheck(self):
        self.devices = [self.device()]
        adapter = type('Adapter', (), {'devices': lambda _: list(self.devices)})()
        controller = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)

        def exited_worker(manager, job, attempt):
            child = subprocess.Popen([sys.executable, '-c', 'pass'])
            child.wait(timeout=5)
            manager._children[attempt] = child

        with patch('mdma.service_workers.ServiceWorkerManager._spawn', exited_worker):
            first = controller.startup()[0]['job_id']
            with self.store.transaction() as db:
                db.execute("UPDATE service_jobs SET outcome='completed',phase='completed',inventory_fingerprint='fp',configuration_fingerprint='cfg' WHERE job_id=?", (first,))
            restarted = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)
            rows = restarted.startup()
            self.assertEqual(len(rows), 2)
            self.assertEqual(__import__('json').loads(rows[1]['request'])['compare_job_id'], first)
            for _ in range(3):
                restarted.changed()
            self.now += 1
            self.assertEqual(len(restarted.tick()), 2)

    def test_failed_start_frees_capacity_for_next_queued_device(self):
        from dataclasses import replace
        first = self.device()
        second = replace(first, object_path='/block/b', reader='/drive/b',
                         device_number=first.device_number + 1, uuid='second')
        self.devices = [first, second]
        self.profiles.append(AutomationProfile('second', 'second', '', False))
        adapter = type('Adapter', (), {'devices': lambda _: list(self.devices)})()
        controller = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)
        with patch.object(controller.manager, 'start', side_effect=OSError('cannot spawn')):
            controller.startup()
        self.assertEqual(len(controller.errors), 1)
        with patch.object(controller.manager, 'start', side_effect=OSError('cannot spawn')):
            controller.tick()
        self.assertEqual(len(controller.errors), 2)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM service_insertions WHERE state='start_failed'").fetchone()[0], 2)

    def test_real_worker_cancel_and_restart_preserves_insertion(self):
        self.devices = [self.device()]
        adapter = type('Adapter', (), {'devices': lambda _: list(self.devices)})()
        fixture = self.path('fixture')
        os.mkdir(fixture)
        ready, release = self.path('ready'), self.path('release')
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write('''import os,time\nfrom types import SimpleNamespace\nimport mdma.removable\nclass FakeUDisks:\n def select(self,path):\n  return SimpleNamespace(object_path=path,device_number=int(os.environ["DEV"]),media_generation=(),uuid="uuid",reader="/drive/a",reader_serial="serial")\n def source(self,path):\n  open(os.environ["READY"],"w").close()\n  while not os.path.exists(os.environ["RELEASE"]): time.sleep(.02)\n  raise RuntimeError("released")\nmdma.removable.UDisks=FakeUDisks\n''')
        env = {'PYTHONPATH': fixture + os.pathsep + os.path.abspath('src'),
               'DEV': str(self.devices[0].device_number), 'READY': ready, 'RELEASE': release}
        with patch.dict(os.environ, env):
            controller = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)
            rows = controller.startup()
            job = rows[0]['job_id']
            deadline = time.monotonic() + 10
            try:
                while not os.path.exists(ready) and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(os.path.exists(ready))
                self.assertEqual(controller.cancel(job)['outcome'], 'cancellation_pending')
                restarted = ServiceController(ServiceConfig(), self.store, adapter, lambda: self.now, devices=adapter.devices)
                self.assertEqual(len(restarted.startup()), 1)
                self.assertEqual(restarted.snapshots()[0]['outcome'], 'cancellation_pending')
            finally:
                open(release, 'w').close()
                while time.monotonic() < deadline:
                    rows = controller.tick()
                    if rows[0]['outcome'] == 'cancelled':
                        break
                    time.sleep(.02)
            self.assertEqual(rows[0]['outcome'], 'cancelled')
            self.now += 1
            restarted.changed()
            self.now += .5
            self.assertEqual(len(restarted.tick()), 1)
            with self.store.transaction() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM service_insertions').fetchone()[0], 1)

    def exercise_independent_workers(self, concurrency):
        from dataclasses import replace
        first = self.device()
        second = replace(first, object_path='/block/b', reader='/drive/b',
                         device_number=first.device_number + 1, uuid='second')
        self.devices = [first, second]
        self.profiles.append(AutomationProfile('second', 'second', '', False))
        adapter = type('Adapter', (), {'devices': lambda _: list(self.devices)})()
        fixture = self.path('parallel-fixture')
        os.mkdir(fixture)
        with open(os.path.join(fixture, 'sitecustomize.py'), 'w', encoding='utf8') as f:
            f.write('''import os,time
from types import SimpleNamespace
import mdma.removable
class FakeUDisks:
 def select(self,path):
  first = path.endswith('/a')
  return SimpleNamespace(object_path=path, device_number=int(os.environ['FIRST_DEV']) + (not first), media_generation=(), uuid='uuid' if first else 'second', reader='/drive/a' if first else '/drive/b', reader_serial='serial')
 def source(self,path):
  name = path[-1]
  open(os.path.join(os.environ['BARRIER'], name + '.ready'), 'w').close()
  while not os.path.exists(os.path.join(os.environ['BARRIER'], name + '.release')): time.sleep(.02)
  raise RuntimeError('fixture released')
mdma.removable.UDisks=FakeUDisks
''')
        env = {'PYTHONPATH': fixture + os.pathsep + os.path.abspath('src'),
               'FIRST_DEV': str(first.device_number), 'BARRIER': self.root}
        controller = ServiceController(ServiceConfig(concurrency=concurrency), self.store,
                                       adapter, lambda: self.now, devices=adapter.devices)
        def wait_for(name):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                controller.tick()
                if os.path.exists(self.path(name + '.ready')):
                    return
                time.sleep(.02)
            self.fail(name + ' worker did not start')
        with patch.dict(os.environ, env):
            try:
                controller.startup()
                wait_for('a')
                if concurrency == 2:
                    wait_for('b')
                    self.assertEqual(len(controller.snapshots()), 2)
                    self.assertTrue(all(row['outcome'] == 'running' for row in controller.snapshots()))
                else:
                    self.assertFalse(os.path.exists(self.path('b.ready')))
                    self.assertEqual(len(controller.snapshots()), 1)
                    open(self.path('a.release'), 'w').close()
                    wait_for('b')
                    rows = controller.snapshots()
                    self.assertEqual([__import__('json').loads(row['request'])['device']['object_path'] for row in rows], ['/block/a', '/block/b'])
            finally:
                for name in ('a', 'b'):
                    open(self.path(name + '.release'), 'a').close()
                for child in list(controller.manager._children.values()):
                    child.wait(timeout=10)
                controller.manager.poll()

    def test_two_independent_sources_run_concurrently(self):
        self.exercise_independent_workers(2)

    def test_two_independent_sources_run_fifo_at_concurrency_one(self):
        self.exercise_independent_workers(1)

    def insert_job(self, job, device, outcome, lifecycle, live=False):
        from dataclasses import asdict
        boot, ticks, _ = _identity(os.getpid()) if live else (None, None, None)
        attempt = job + '-attempt'
        with self.store.transaction() as db:
            db.execute('INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)',
                       (job, job, 'camera', json.dumps({'device': asdict(device), 'profile': 'camera'}),
                        device.device_number, device_claim_key(device.device_number), outcome, outcome, attempt))
            db.execute('INSERT INTO worker_attempts VALUES (?,?,?,?,?,?,?)',
                       (attempt, job, boot, os.getpid() if live else None, ticks,
                        device_claim_key(device.device_number), lifecycle))

    def test_historical_job_does_not_block_independent_source_or_resume(self):
        from dataclasses import replace
        first = self.device()
        second = replace(first, object_path='/block/b', reader='/drive/b',
                         device_number=first.device_number + 1, uuid='second')
        third = replace(first, object_path='/block/c', reader='/drive/c',
                        device_number=first.device_number + 2, uuid='third')
        self.insert_job('old', first, 'completed', 'exited')
        self.insert_job('current', first, 'running', 'running', live=True)
        self.insert_job('waiting', third, 'waiting', 'exited')
        self.devices = [second]
        self.profiles.append(AutomationProfile('second', 'second', '', False))
        adapter = type('Adapter', (), {'devices': lambda _: list(self.devices)})()
        controller = ServiceController(ServiceConfig(concurrency=2), self.store, adapter, lambda: self.now, devices=adapter.devices)
        with claim_device(first.device_number), patch.object(controller.manager, '_spawn'):
            rows = controller.startup()
            self.assertEqual(len(rows), 4)
            self.assertEqual(json.loads(rows[-1]['request'])['device']['object_path'], '/block/b')
            with self.assertRaisesRegex(ValueError, 'concurrency limit'):
                controller.resume('waiting')

        # The same historical row must also not block resume when one slot is free.
        with self.store.transaction() as db:
            db.execute("UPDATE service_jobs SET outcome='completed' WHERE job_id=?", (rows[-1]['job_id'],))
            db.execute("UPDATE worker_attempts SET lifecycle='exited' WHERE attempt_id=?", (rows[-1]['current_attempt'],))
        with claim_device(first.device_number), patch.object(controller.manager, '_spawn'):
            self.assertEqual(controller.resume('waiting'), 'waiting')

    def test_ownership_pending_keeps_capacity_with_exited_attempt(self):
        first = self.device()
        self.insert_job('pending', first, 'ownership_pending', 'exited')
        adapter = type('Adapter', (), {'devices': lambda _: []})()
        controller = ServiceController(ServiceConfig(concurrency=1), self.store, adapter, lambda: self.now, devices=adapter.devices)
        with claim_device(first.device_number):
            controller.startup()
            self.assertEqual(controller.snapshots()[0]['outcome'], 'ownership_pending')
            self.assertEqual(controller._occupied_slots(), 1)
            with self.assertRaisesRegex(ValueError, 'concurrency limit'):
                controller.resume('pending')
