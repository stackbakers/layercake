import json
import os
import tempfile
import unittest
from concurrent.futures import Future
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mdma.removable import UDisks, BLOCK, DRIVE, FILESYSTEM
from mdma.service_dbus import AutoRemoval
from mdma.service_workers import _source_identity
from mdma.state import StateStore
from tests.test_removable import FakeTransport, CARD, READER


class AutoRemovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = StateStore(os.path.join(self.tmp.name, 'state.sqlite'))
        self.transport = FakeTransport()
        self.transport.unmount = Mock(side_effect=lambda path: self.transport.objects[path][FILESYSTEM].update(MountPoints=[]))
        self.udisks = UDisks(self.transport)
        device = asdict(self.udisks.select(CARD))
        self.identity = _source_identity(device)
        result = {'status': 'completed', 'job_id': 'job', 'selected_media': {'confirmed': 1, 'total': 1},
                  'groups': {'confirmed': 1, 'total': 1}, 'backend_errors': [],
                  'backup_coverage': {'selected_media_confirmed': True, 'whole_card_covered': False}}
        with self.store.transaction() as db:
            db.execute('INSERT INTO targets VALUES (?,?,?,?)', ('target', b'/target', 'ext4', 'now'))
            db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?)', ('job', 'target', '{}', '{}', '{}', 'completed', 'now', 'now', None))
            db.execute('INSERT INTO groups VALUES (?,?,?,?,?)', ('job', 'group', 'confirmed', b'receipt', 'now'))
            db.execute('INSERT INTO receipts VALUES (?,?,?,?,?,?)', (b'receipt', 'job', 'group', 'target', 'hash', 'now'))
            db.execute("INSERT INTO service_jobs(job_id,core_job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt,snapshot) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       ('job', 'job', 'insert', 'photos', json.dumps({'device': device}), device['device_number'], 'claim', 'completed', 'completed', 'attempt', json.dumps({'result': result})))
            db.execute("INSERT INTO worker_attempts(attempt_id,job_id,claim_key,lifecycle) VALUES (?,?,?,?)", ('attempt', 'job', 'claim', 'exited'))
        self.controller = SimpleNamespace(store=self.store, udisks=self.udisks, config=SimpleNamespace(config_path=None))
        self.notifier = Mock()
        self.profile = SimpleNamespace(name='photos', auto_unmount=True, filesystem_uuid=device['uuid'], reader_serial=device['reader_serial'])
        self.profiles = patch('mdma.service_dbus.load_configured_device_profiles', return_value=[self.profile])
        self.profiles.start()
        self.addCleanup(self.profiles.stop)
        self.automatic = AutoRemoval(self.controller, self.notifier, self.submit, lambda fn: fn())

    def row(self):
        with self.store.transaction() as db:
            db.row_factory = __import__('sqlite3').Row
            return dict(db.execute('SELECT * FROM service_jobs').fetchone())

    @staticmethod
    def submit(fn):
        future = Future()
        try:
            future.set_result(fn())
        except Exception as exc:
            future.set_exception(exc)
        return future

    def status(self):
        with self.store.transaction() as db:
            return db.execute('SELECT status FROM service_removals').fetchall()

    def test_success_and_unknown_files_are_reported_once(self):
        self.automatic.observe(self.row())
        self.automatic.observe(self.row())
        self.assertEqual(self.status(), [('unmounted',)])
        self.transport.unmount.assert_called_once_with(CARD)
        self.notifier.notify_result.assert_called_once_with('completed', unknown_files=True, removal='unmounted')

    def test_default_off_failed_and_unconfirmed_never_unmount(self):
        self.profile.auto_unmount = False
        self.automatic.observe(self.row())
        self.profile.auto_unmount = True
        with self.store.transaction() as db:
            db.execute("UPDATE service_jobs SET outcome='failed'")
        self.automatic.observe(self.row())
        with self.store.transaction() as db:
            db.execute("UPDATE service_jobs SET outcome='completed'")
            db.execute("UPDATE groups SET state='pending'")
        self.automatic.observe(self.row())
        self.assertEqual(self.status(), [])
        self.transport.unmount.assert_not_called()

    def test_swapped_medium_is_not_unmounted(self):
        self.transport.objects[READER][DRIVE]['TimeMediaDetected'] = 999
        self.automatic.observe(self.row())
        self.assertEqual(self.status(), [('failed',)])
        self.transport.unmount.assert_not_called()
        self.notifier.notify_result.assert_called_once_with('completed', unknown_files=True, removal='failed')

    def test_busy_claim_is_failure_without_unmount(self):
        from mdma.source_claim import claim_device
        with claim_device(self.row()['device_number']):
            self.automatic.observe(self.row())
        self.assertEqual(self.status(), [('failed',)])
        self.transport.unmount.assert_not_called()

    def test_restart_does_not_repeat_unclear_intent(self):
        self.assertTrue(self.store.begin_removal('job', self.identity))
        self.automatic.observe(self.row())
        self.automatic.observe(self.row())
        self.assertEqual(self.status(), [('intent',)])
        self.transport.unmount.assert_not_called()
        self.notifier.notify_result.assert_called_once_with('completed', unknown_files=True, removal='uncertain')

    def test_live_worker_and_missing_receipt_are_ineligible(self):
        with self.store.transaction() as db:
            db.execute("UPDATE worker_attempts SET lifecycle='running'")
        self.automatic.observe(self.row())
        with self.store.transaction() as db:
            db.execute("UPDATE worker_attempts SET lifecycle='exited'")
            db.execute('DELETE FROM receipts')
        self.automatic.observe(self.row())
        self.assertEqual(self.status(), [])

    def test_worker_state_changed_after_intent_is_rechecked_under_claim(self):
        def submit_after_change(fn):
            with self.store.transaction() as db:
                db.execute("UPDATE service_jobs SET outcome='waiting'")
            return self.submit(fn)
        self.automatic.submit = submit_after_change
        self.automatic.observe(self.row())
        self.assertEqual(self.status(), [('failed',)])
        self.transport.unmount.assert_not_called()
