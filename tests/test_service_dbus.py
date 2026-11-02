import json
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from mdma.service_dbus import RequestError, SessionAdapter, job_snapshot
from mdma.removable import Filesystem

DEVICE = "/org/freedesktop/UDisks2/block_devices/test"

def device():
    return Filesystem(DEVICE, "/org/freedesktop/UDisks2/drives/test", "serial", "/dev/test", 2, "uuid", "CARD", (1, 2), ())


class AdapterTests(unittest.TestCase):
    def setUp(self):
        @contextmanager
        def transaction():
            yield SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: None))
        self.row = {'job_id': 'job', 'sequence': 9, 'phase': 'target_verification',
                    'outcome': 'cancellation_pending', 'device_number': 1,
                    'snapshot': json.dumps({'total_bytes': None, 'verified_bytes': 12,
                                             'secret': 'sensitive'}),
                    'request': '{"password":"sensitive"}'}
        self.controller = SimpleNamespace(snapshots=lambda: [self.row],
            config=SimpleNamespace(config_path=None, concurrency=1),
            store=SimpleNamespace(transaction=transaction, begin_manual_removal=lambda *args: None,
                                  finish_manual_removal=lambda *args: None),
            udisks=SimpleNamespace(devices=lambda: []), _occupied_slots=lambda: 0,
            _occupies_slot=lambda row: True)
        self.adapter = SessionAdapter(self.controller, lambda: self.controller.udisks.devices())

    def test_snapshot_is_redacted_and_indeterminate(self):
        snapshot = job_snapshot(self.row)
        self.assertIsNone(snapshot['total_bytes'])
        self.assertEqual(snapshot['verified_bytes'], 12)
        self.assertTrue(snapshot['cancellation_pending'])
        self.assertNotIn('sensitive', json.dumps(snapshot))
        projected = json.loads(self.adapter.call('GetJob', 1, 'job'))
        self.assertEqual(projected['sequence'], snapshot['sequence'])
        self.assertTrue(projected['cancellation_pending'])

    def test_resume_projection_obeys_capacity_and_removal(self):
        self.row['outcome'] = 'waiting'
        self.controller._occupies_slot = lambda row: False
        with patch('mdma.service_dbus._claim_free', return_value=True):
            self.assertTrue(json.loads(self.adapter.call('GetJob', 1, 'job'))['actions']['resume']['allowed'])
            self.controller._occupied_slots = lambda: 1
            self.assertFalse(json.loads(self.adapter.call('GetJob', 1, 'job'))['actions']['resume']['allowed'])
            self.controller._occupied_slots = lambda: 0
            self.adapter.removal_pending = lambda: True
            self.assertFalse(json.loads(self.adapter.call('GetJob', 1, 'job'))['actions']['resume']['allowed'])

    def test_start_on_other_device_reports_capacity_busy(self):
        selected = device()
        self.controller.udisks.devices = lambda: [selected]
        self.controller.manager = SimpleNamespace(poll=lambda: [self.row])
        profile = SimpleNamespace(name='test', matches=lambda device: True)
        with patch('mdma.service_dbus._claim_free', return_value=True), \
             patch('mdma.service_dbus.load_configured_device_profiles', return_value=[profile]):
            projected = self.adapter.devices()['devices'][0]
            self.assertFalse(projected['can_start'])
            self.assertTrue(projected['can_eject'])
            self.assertEqual(projected['start_reason'], 'Worker concurrency limit reached')
            with self.assertRaises(RequestError) as error:
                self.adapter.call('StartImport', 1, DEVICE, 'test')
            self.assertEqual(error.exception.name, 'Busy')

    def test_attempt_identity_controls_actions_and_enforcement(self):
        self.row.update(current_attempt='attempt', outcome='waiting')
        attempt = ['boot', 123, 456, 'finished']
        @contextmanager
        def transaction():
            yield SimpleNamespace(execute=lambda query, *args: SimpleNamespace(
                fetchone=lambda: tuple(attempt) if 'worker_attempts' in query else None))
        self.controller.store.transaction = transaction
        self.controller._occupies_slot = lambda row: False
        self.controller.manager = SimpleNamespace(poll=lambda: [self.row])
        self.controller.resume = lambda job: 'resumed'
        with patch('mdma.service_dbus._claim_free', return_value=True), \
             patch('mdma.service_dbus._identity_state', return_value='live'):
            snapshot = json.loads(self.adapter.call('GetJob', 1, 'job'))
            self.assertEqual(snapshot['worker_state'], 'running')
            self.assertFalse(snapshot['actions']['resume']['allowed'])
            with self.assertRaises(RequestError) as error:
                self.adapter.call('Resume', 1, 'job')
            self.assertEqual(error.exception.name, 'Busy')
        with patch('mdma.service_dbus._claim_free', return_value=True), \
             patch('mdma.service_dbus._identity_state', return_value='unknown'):
            self.assertFalse(self.adapter._snapshot(self.row)['actions']['resume']['allowed'])
            with self.assertRaises(RequestError):
                self.adapter.call('Resume', 1, 'job')
        attempt[3] = 'exited'  # The manager has durably reconciled the exit.
        with patch('mdma.service_dbus._claim_free', return_value=True), \
             patch('mdma.service_dbus._identity_state', return_value='dead'):
            self.assertTrue(self.adapter._snapshot(self.row)['actions']['resume']['allowed'])
            self.assertEqual(self.adapter.call('Resume', 1, 'job'), 'resumed')
        with patch('mdma.service_dbus._claim_free', return_value=False), \
             patch('mdma.service_dbus._identity_state', return_value='dead'):
            self.assertFalse(self.adapter._snapshot(self.row)['actions']['resume']['allowed'])

    def test_cancel_requires_live_current_attempt(self):
        self.row.update(current_attempt='attempt', outcome='running')
        @contextmanager
        def transaction():
            yield SimpleNamespace(execute=lambda query, *args: SimpleNamespace(
                fetchone=lambda: ('boot', 123, 456, 'running') if 'worker_attempts' in query else None))
        self.controller.store.transaction = transaction
        self.controller.manager = SimpleNamespace(poll=lambda: [self.row])
        self.controller.cancel = lambda job: self.row
        with patch('mdma.service_dbus._claim_free', return_value=True):
            for state, allowed in [('live', True), ('unknown', False), ('dead', False)]:
                with self.subTest(state=state), patch('mdma.service_dbus._identity_state', return_value=state):
                    self.assertEqual(self.adapter._snapshot(self.row)['actions']['cancel']['allowed'], allowed)
                    if allowed:
                        self.adapter.call('Cancel', 1, 'job')
                    else:
                        with self.assertRaises(RequestError):
                            self.adapter.call('Cancel', 1, 'job')

    def test_removal_and_claim_block_eject_projection_and_call(self):
        selected = device()
        self.controller.udisks.devices = lambda: [selected]
        self.controller.udisks.eject = lambda selector, **kwargs: {'removal': {'status': 'unmounted'}}
        with patch('mdma.service_dbus.load_configured_device_profiles', return_value=[]):
            for claimed, removal in [(True, False), (False, True), (False, False)]:
                with self.subTest(claimed=claimed, removal=removal), \
                     patch('mdma.service_dbus._claim_free', return_value=not claimed):
                    self.adapter.removal_pending = lambda: removal
                    projected = self.adapter.devices()['devices'][0]['can_eject']
                    self.assertEqual(projected, not (claimed or removal))
                    if projected:
                        self.adapter.call('Eject', 1, DEVICE)
                    else:
                        with self.assertRaises(RequestError) as error:
                            self.adapter.call('Eject', 1, DEVICE)
                        self.assertEqual(error.exception.name, 'Busy')

    def test_target_display_uses_saved_binding_without_credentials(self):
        @contextmanager
        def transaction():
            plan = {'effective_configuration': {'target': {'kind': 'ssh', 'root': '/archive/photos', 'user': 'secret'}}}
            yield SimpleNamespace(execute=lambda query, *args: SimpleNamespace(fetchone=lambda: (json.dumps(plan),) if 'saved_plan' in query else None))
        self.controller.store.transaction = transaction
        with patch('mdma.service_dbus._claim_free', return_value=True):
            result = json.loads(self.adapter.call('GetJob', 1, 'job'))
        self.assertEqual(result['target'], 'SSH: photos')
        self.assertNotIn('secret', json.dumps(result))

    def test_device_errors_and_eject_results_are_redacted(self):
        from mdma.removable import DeviceError
        self.controller.udisks.devices = lambda: (_ for _ in ()).throw(DeviceError('private'))
        with self.assertRaises(RequestError) as error:
            self.adapter.call('Eject', 1, DEVICE)
        self.assertEqual(error.exception.name, 'Unavailable')
        self.assertNotIn('private', str(error.exception))
        self.controller.udisks.devices = lambda: [device()]
        self.controller.udisks.eject = lambda selector, **kwargs: {'removal': {'status': 'failed', 'error': 'private'}, 'filesystems': []}
        with patch('mdma.service_dbus._claim_free', return_value=True):
            result = json.loads(self.adapter.call('Eject', 1, DEVICE))
        self.assertEqual(result['removal']['error_code'], 'unmount_failed')
        self.assertNotIn('private', json.dumps(result))

    def test_named_errors_for_version_and_missing_job(self):
        for method, args, name in [('ListJobs', (2,), 'UnsupportedVersion'),
                                   ('GetJob', (1, 'missing'), 'InvalidRequest'),
                                   ('Cancel', (1, 'missing'), 'InvalidRequest')]:
            with self.subTest(method=method), self.assertRaises(RequestError) as error:
                self.adapter.call(method, *args)
            self.assertEqual(error.exception.name, name)

    def test_completed_snapshot_preserves_coverage_without_private_diagnostics(self):
        self.row.update(outcome='completed', phase='completed', profile='photos',
                        request=json.dumps({'device': {'label': 'CARD', 'reader_serial': 'secret'}}),
                        snapshot=json.dumps({'result': {
                            'backup_coverage': {'status': 'historical_import_result',
                                                'selected_media_confirmed': True,
                                                'whole_card_covered': False},
                            'last_verified_at': '2026-01-01T00:00:00Z',
                            'issues': ['secret path'], 'backend_errors': []}}))
        snapshot = job_snapshot(self.row)
        self.assertEqual(snapshot['source'], 'CARD')
        self.assertEqual(snapshot['target'], 'photos')
        self.assertTrue(snapshot['coverage']['selected_media_confirmed'])
        self.assertFalse(snapshot['coverage']['whole_card_covered'])
        self.assertEqual(snapshot['outcome'], 'completed_with_issues')
        self.assertEqual(snapshot['last_verified_at'], '2026-01-01T00:00:00Z')
        self.assertTrue(snapshot['issues'])
        self.assertNotIn('secret', json.dumps(snapshot))

    def test_phase_and_safe_backend_error_survive_projection(self):
        self.row['snapshot'] = json.dumps({'phase_bytes_completed': None, 'phase_bytes_total': None,
            'verified_bytes': 100, 'total_bytes': 100,
            'backend_errors': [{'code': 'ssh_connection_unavailable', 'message': 'secret', 'retryable': False}]})
        snapshot = job_snapshot(self.row)
        self.assertIsNone(snapshot['phase_bytes_completed'])
        self.assertIsNone(snapshot['phase_bytes_total'])
        self.assertEqual(snapshot['backend_errors'][0]['code'], 'ssh_connection_unavailable')
        self.assertTrue(snapshot['backend_errors'][0]['retryable'])
        self.assertNotIn('secret', json.dumps(snapshot))

    def test_all_methods_reject_version_first(self):
        for method, args in [('ListDevices', ()), ('ListJobs', ()), ('GetJob', ('x',)),
                             ('StartImport', ('x', 'y')), ('Cancel', ('x',)),
                             ('Resume', ('x',)), ('Eject', ('x',))]:
            with self.subTest(method=method), self.assertRaises(RequestError) as error:
                self.adapter.call(method, 2, *args)
            self.assertEqual(error.exception.name, 'UnsupportedVersion')

    def test_devices_do_not_expose_raw_identity(self):
        device = Filesystem(DEVICE, '/drive', 'sensitive', '/dev/test', 1, 'uuid', 'CARD', (1, 2), ())
        self.controller.udisks.devices = lambda: [device]
        self.controller._occupies_slot = lambda row: True
        with patch('mdma.service_dbus.load_configured_device_profiles', return_value=[]):
            snapshot = json.loads(self.adapter.call('ListDevices', 1))
        self.assertFalse(snapshot['devices'][0]['can_eject'])
        self.assertNotIn('sensitive', json.dumps(snapshot))


class PrivateBusTests(unittest.TestCase):
    def test_eject_waits_for_backend_without_blocking_job_queries(self):
        import os
        import shutil
        import subprocess
        import sys
        import tempfile
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('private D-Bus tools unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        daemon = '''
import time
import mdma.removable
from gi.repository import Gio
class FakeUDisks:
    def __init__(self):
        self.transport = type('Transport', (), {'bus': Gio.bus_get_sync(Gio.BusType.SESSION, None)})()
    def devices(self):
        return [mdma.removable.Filesystem('/org/freedesktop/UDisks2/block_devices/test', '/drive', 'serial', '/dev/test', 123, 'uuid', 'CARD', (1, 2), ())]
    def eject(self, selector, **kwargs):
        time.sleep(2)
        return {'removal': {'status': 'unmounted', 'ready': True}}
mdma.removable.UDisks = FakeUDisks
from mdma.service_dbus import run_daemon
run_daemon()
'''
        harness = '''
import os, subprocess, sys, time
daemon = subprocess.Popen([sys.executable, '-c', os.environ['MDMA_TEST_DAEMON']])
base = ['gdbus', 'call', '--session', '--dest', 'org.mdma.Importer1', '--object-path', '/org/mdma/Importer1', '--method']
try:
    for _ in range(100):
        ready = subprocess.run(base + ['org.mdma.Importer1.ListJobs', '1'], capture_output=True, text=True)
        if ready.returncode == 0: break
        if daemon.poll() is not None: raise AssertionError('daemon exited')
        time.sleep(.05)
    else: raise AssertionError(ready.stderr)
    for _ in range(100):
        ready = subprocess.run(base + ['org.mdma.Importer1.ListDevices', '1'], capture_output=True, text=True)
        if ready.returncode == 0: break
        time.sleep(.05)
    else: raise AssertionError(ready.stderr)
    eject = subprocess.Popen(base + ['org.mdma.Importer1.Eject', '1', '/org/freedesktop/UDisks2/block_devices/test'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(.3)
    assert eject.poll() is None, 'eject replied before backend completed'
    for name, args in [('ListDevices', []), ('ListJobs', []), ('GetJob', ['missing']),
                       ('StartImport', ['/org/freedesktop/UDisks2/block_devices/test', 'profile']), ('Cancel', ['missing']),
                       ('Resume', ['missing']), ('Eject', ['/org/freedesktop/UDisks2/block_devices/test'])]:
        invalid = subprocess.run(base + ['org.mdma.Importer1.' + name, '2'] + args,
                                 capture_output=True, text=True, timeout=1)
        assert invalid.returncode != 0 and 'UnsupportedVersion' in invalid.stderr, (name, invalid.stderr)
    query = subprocess.run(base + ['org.mdma.Importer1.ListJobs', '1'], capture_output=True, text=True, timeout=1)
    assert query.returncode == 0, query.stderr
    busy = subprocess.run(base + ['org.mdma.Importer1.Eject', '1', '/org/freedesktop/UDisks2/block_devices/test'], capture_output=True, text=True, timeout=1)
    assert busy.returncode != 0 and 'Busy' in busy.stderr, busy.stderr
    out, err = eject.communicate(timeout=5)
    assert eject.returncode == 0 and 'unmounted' in out, (out, err)
finally:
    daemon.terminate()
    daemon.wait(timeout=5)
'''
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp,
                       MDMA_TEST_DAEMON=daemon)
            result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', harness],
                                    env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_blocked_startup_discovery_keeps_job_methods_responsive(self):
        import os
        import shutil
        import subprocess
        import sys
        import tempfile
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('private D-Bus tools unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        daemon = """
import os, time
import mdma.removable
from gi.repository import Gio
class FakeUDisks:
    def __init__(self):
        self.transport = type('Transport', (), {'bus': Gio.bus_get_sync(Gio.BusType.SESSION, None)})()
    def devices(self):
        open(os.environ['DISCOVERY_STARTED'], 'w').close()
        while not os.path.exists(os.environ['DISCOVERY_RELEASE']): time.sleep(.01)
        return []
mdma.removable.UDisks = FakeUDisks
from mdma.service_dbus import run_daemon
run_daemon()
"""
        harness = """
import os, subprocess, sys, time
p = subprocess.Popen([sys.executable, '-c', os.environ['MDMA_TEST_DAEMON']])
base = ['gdbus', 'call', '--session', '--dest', 'org.mdma.Importer1', '--object-path', '/org/mdma/Importer1', '--method', 'org.mdma.Importer1.']
def call(name, *args):
    command = base.copy(); command[-1] += name
    return subprocess.run(command + list(args), capture_output=True, text=True, timeout=2)
try:
    for _ in range(100):
        if os.path.exists(os.environ['DISCOVERY_STARTED']): break
        if p.poll() is not None: raise AssertionError('daemon exited')
        time.sleep(.05)
    else: raise AssertionError('discovery never started')
    assert call('ListJobs', '1').returncode == 0
    for name in ('GetJob', 'Cancel'):
        result = call(name, '1', 'missing')
        assert result.returncode != 0 and 'InvalidRequest' in result.stderr, result.stderr
    for name, args in [('ListDevices', ()), ('StartImport', ('/org/freedesktop/UDisks2/block_devices/test', 'profile')), ('Eject', ('/org/freedesktop/UDisks2/block_devices/test',))]:
        result = call(name, '1', *args)
        assert result.returncode != 0 and 'Unavailable' in result.stderr, (name, result.stderr)
    open(os.environ['DISCOVERY_RELEASE'], 'w').close()
    for _ in range(100):
        result = call('ListDevices', '1')
        if result.returncode == 0: break
        time.sleep(.05)
    else: raise AssertionError(result.stderr)
finally:
    open(os.environ['DISCOVERY_RELEASE'], 'w').close()
    p.terminate(); p.wait(timeout=5)
"""
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp,
                       MDMA_TEST_DAEMON=daemon, DISCOVERY_STARTED=os.path.join(tmp, 'started'),
                       DISCOVERY_RELEASE=os.path.join(tmp, 'release'))
            result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', harness],
                                    env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_real_daemon_process_rejects_second_owner_and_bad_version(self):
        import os
        import shutil
        import subprocess
        import sys
        import tempfile
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('private D-Bus tools unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        daemon = '''
import mdma.removable
from gi.repository import Gio
class FakeUDisks:
    def __init__(self):
        self.transport = type("Transport", (), {"bus": Gio.bus_get_sync(Gio.BusType.SESSION, None)})()
    def devices(self): return []
mdma.removable.UDisks = FakeUDisks
from mdma.service_dbus import run_daemon
try:
    run_daemon()
except RuntimeError as exc:
    print(exc, flush=True)
    raise SystemExit(3)
'''
        harness = '''
import os, subprocess, sys, time
cmd = [sys.executable, '-c', os.environ['MDMA_TEST_DAEMON']]
first = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
try:
    call = ['gdbus', 'call', '--session', '--dest', 'org.mdma.Importer1', '--object-path', '/org/mdma/Importer1', '--method', 'org.mdma.Importer1.ListJobs']
    for _ in range(100):
        result = subprocess.run(call + ['1'], capture_output=True, text=True)
        if result.returncode == 0: break
        if first.poll() is not None: raise AssertionError(first.stderr.read())
        time.sleep(.05)
    else: raise AssertionError(result.stderr)
    assert 'schema_version' in result.stdout, result.stdout
    invalid = subprocess.run(call + ['2'], capture_output=True, text=True)
    assert invalid.returncode != 0 and 'UnsupportedVersion' in invalid.stderr, invalid.stderr
    second = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    assert second.returncode == 3 and 'another mdma daemon' in second.stdout, (second.stdout, second.stderr)
finally:
    first.terminate()
    first.wait(timeout=5)
'''
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp,
                       MDMA_TEST_DAEMON=daemon)
            result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', harness],
                                    env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
