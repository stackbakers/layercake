"""The public action projection shares the durable worker event sequence."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from mdma.service_controller import ServiceConfig, ServiceController
from mdma.service_dbus import SessionAdapter, WorkerEventBridge
from mdma.service_workers import _ProgressRecorder, _transition
from mdma.state import StateStore


class PolicySequenceTests(unittest.TestCase):
    def test_resume_bridge_never_emits_stale_action_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(os.path.join(directory, 'state'))
            controller = ServiceController(ServiceConfig(concurrency=1), store, None, devices=lambda: [])
            manager = controller.manager
            with store.transaction() as db:
                db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)", ('job', 'i', 'p', '{}', 1, 'key', 'waiting', 'waiting', 'a'))
                db.execute("INSERT INTO worker_attempts VALUES (?,?,?,?,?,?,?)", ('a', 'job', None, None, None, 'key', 'exited'))
                _transition(db, 'job', 'a', 'waiting', force=True)
            adapter = SessionAdapter(controller, lambda: [])
            seen = []
            glib = SimpleNamespace(timeout_add=lambda *args: 1, source_remove=lambda *args: None)
            bridge = WorkerEventBridge(controller, adapter, glib, lambda *args: seen.append(args), lambda row: None)
            child = SimpleNamespace(poll=lambda: None)
            with patch('mdma.service_workers._claim_free', return_value=True), patch('mdma.service_dbus._claim_free', return_value=True), patch('mdma.service_workers.subprocess.Popen', return_value=child):
                bridge.replay()
                self.assertTrue(json.loads(seen[-1][2])['actions']['resume']['allowed'])
                seen.clear()
                manager.resume('job')
                bridge.replay()
                self.assertTrue(seen)
                for _, sequence, encoded in seen:
                    snapshot = json.loads(encoded)
                    self.assertEqual(snapshot['sequence'], sequence)
                    self.assertEqual(snapshot['outcome'], 'prepared')
                    self.assertFalse(snapshot['actions']['resume']['allowed'])
                    self.assertNotEqual(snapshot['worker_state'], 'stopped')
                before = json.loads(adapter.call('GetJob', 1, 'job'))['sequence']
                bridge.replay()
                self.assertEqual(json.loads(adapter.call('GetJob', 1, 'job'))['sequence'], before)
            for fd in manager.reader_fds():
                os.close(fd)
            bridge.close()

    def test_state_transitions_invalidate_but_core_phase_preserves_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(os.path.join(directory, 'state'))
            with store.transaction() as db:
                db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)", ('job', 'i', 'p', '{}', 1, 'key', 'prepared', 'prepared', 'a'))
            projection = {'worker_state': 'stopped', 'actions': {'resume': {'allowed': True}}}
            for outcome in ('prepared', 'running', 'cancellation_pending'):
                with self.subTest(outcome=outcome), store.transaction() as db:
                    db.execute('UPDATE service_jobs SET snapshot=? WHERE job_id=?', (json.dumps({'_public_projection': projection}), 'job'))
                    _transition(db, 'job', 'a', outcome, force=True)
                    event = json.loads(db.execute('SELECT snapshot FROM service_jobs WHERE job_id=?', ('job',)).fetchone()[0])
                    self.assertNotIn('_public_projection', event)
            with store.transaction() as db:
                db.execute("UPDATE service_jobs SET outcome='running', phase='scanning', snapshot=? WHERE job_id='job'", (json.dumps({'_public_projection': projection}),))
            recorder = _ProgressRecorder(store, 'job', 'a')
            recorder({'phase': 'copying', 'outcome': None})
            with store.transaction() as db:
                event = json.loads(db.execute("SELECT snapshot FROM service_jobs WHERE job_id='job'").fetchone()[0])
            self.assertEqual(event['_public_projection'], projection)

    def test_real_bridge_replays_each_core_phase_and_legacy_event(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(os.path.join(directory, 'state'))
            controller = ServiceController(ServiceConfig(concurrency=1), store, None, devices=lambda: [])
            with store.transaction() as db:
                db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)", ('job', 'i', 'p', '{}', 1, 'key', 'running', 'scanning', 'a'))
                db.execute("INSERT INTO worker_attempts VALUES (?,?,?,?,?,?,?)", ('a', 'job', None, None, None, 'key', 'exited'))
                _transition(db, 'job', 'a', 'running', force=True)
            adapter = SessionAdapter(controller, lambda: [])
            seen = []
            glib = SimpleNamespace(timeout_add=lambda *args: 1, source_remove=lambda *args: None)
            bridge = WorkerEventBridge(controller, adapter, glib, lambda *args: seen.append(args), lambda row: None)
            with patch('mdma.service_dbus._claim_free', return_value=True):
                bridge.replay()
                self.assertEqual(json.loads(seen[0][2])['phase'], 'running')
                self.assertFalse(json.loads(seen[0][2])['actions']['resume']['allowed'])
                seen.clear()
                recorder = _ProgressRecorder(store, 'job', 'a')
                phases = ('source_hashing', 'copying', 'target_verification', 'finalizing')
                for count, phase in enumerate(phases, 1):
                    recorder({'phase': phase, 'outcome': None, 'files_completed': count})
                bridge.replay()
                snapshots = [json.loads(item[2]) for item in seen]
                self.assertEqual([item['phase'] for item in snapshots], list(phases))
                self.assertEqual([item['files_completed'] for item in snapshots], [1, 2, 3, 4])
                self.assertEqual([item['sequence'] for item in snapshots], [item[1] for item in seen])
                self.assertEqual(sorted(item[1] for item in seen), [item[1] for item in seen])
            bridge.close()

    def test_capacity_claim_removal_and_worker_progress_are_sequenced(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(os.path.join(directory, 'state'))
            controller = ServiceController(ServiceConfig(concurrency=1), store, None, devices=lambda: [])
            with store.transaction() as db:
                db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)", ('job', 'i', 'p', '{}', 1, 'key', 'waiting', 'waiting', 'a'))
                db.execute("INSERT INTO worker_attempts VALUES (?,?,?,?,?,?,?)", ('a', 'job', None, None, None, 'key', 'exited'))
                _transition(db, 'job', 'a', 'waiting', force=True)
            adapter = SessionAdapter(controller, lambda: [])
            seen = []
            class GLib:
                @staticmethod
                def timeout_add(*args): return 1
                @staticmethod
                def source_remove(*args): pass
            bridge = WorkerEventBridge(controller, adapter, GLib, lambda *args: seen.append(args), lambda row: None)
            claimed = set()
            removing = [False]
            adapter.removal_pending = lambda: removing[0]
            with patch('mdma.service_dbus._claim_free', side_effect=lambda number: number not in claimed), patch('mdma.service_controller._claim_free', return_value=True):
                def check(allowed, previous=None):
                    bridge.replay()
                    snapshot = json.loads(adapter.call('GetJob', 1, 'job'))
                    self.assertEqual(snapshot['actions']['resume']['allowed'], allowed)
                    if previous is not None:
                        self.assertGreater(snapshot['sequence'], previous)
                    self.assertEqual(json.loads([item for item in seen if item[0] == 'job'][-1][2]), snapshot)
                    self.assertEqual(json.loads(adapter.call('ListJobs', 1))['jobs'][0], snapshot)
                    return snapshot['sequence']
                seq = check(True)
                self.assertEqual(check(True), seq)
                with store.transaction() as db:
                    db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)", ('other', 'i2', 'p', '{}', 2, 'key2', 'prepared', 'prepared', 'b'))
                    db.execute("INSERT INTO worker_attempts VALUES (?,?,?,?,?,?,?)", ('b', 'other', None, None, None, 'key2', 'exited'))
                    _transition(db, 'other', 'b', 'prepared', force=True)
                seq = check(False, seq)
                with store.transaction() as db:
                    db.execute("UPDATE service_jobs SET outcome='waiting', phase='waiting' WHERE job_id='other'")
                seq = check(True, seq)
                claimed.add(1)
                seq = check(False, seq)
                claimed.clear()
                seq = check(True, seq)
                removing[0] = True
                seq = check(False, seq)
                removing[0] = False
                seq = check(True, seq)
                recorder = _ProgressRecorder(store, 'job', 'a')
                recorder({'phase': 'waiting', 'outcome': None, 'files_completed': 5})
                bridge.replay()
                current = json.loads(adapter.call('GetJob', 1, 'job'))
                self.assertGreater(current['sequence'], seq)
                self.assertEqual(current['files_completed'], 5)
                self.assertEqual(json.loads([item for item in seen if item[0] == 'job'][-1][2]), current)
            bridge.close()
