"""Daemon contract against a private, wire-level UDisks object manager."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest


class PrivateWireTests(unittest.TestCase):
    def test_real_import_notifications_and_optional_unmount(self):
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('private D-Bus tools unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        harness = r'''
import ast, json, os, sqlite3, subprocess, sys, time
from unittest.mock import patch
from mdma.local_target import initialize_local_target
from tests.test_removable import CARD
root = os.environ['FIXTURE_CONTROL']
source, target = os.environ['FIXTURE_SOURCE'], os.path.join(root, 'target')
os.makedirs(os.path.join(source, 'DCIM')); os.mkdir(target)
for name, data in [('A.JPG', b'real image bytes'), ('A.XMP', b'real sidecar bytes')]:
    with open(os.path.join(source, 'DCIM', name), 'wb') as f: f.write(data)
scenario = os.environ['SCENARIO']
if scenario == 'unknown':
    with open(os.path.join(source, 'DCIM', 'notes.xyz'), 'wb') as f: f.write(b'unknown data')
with patch('mdma.targets.filesystem_type', return_value='ext4'):
    initialize_local_target(target)
with open(os.path.join(root, 'config.toml'), 'w') as f:
    f.write('version = 1\n[profiles.test.target]\nkind = "local"\nroot = "' + target + '"\n'
            '[profiles.test.device]\nfilesystem_uuid = "copied"\nauto_import = ' + ('true' if scenario == 'auto_burst' else 'false') + '\nauto_unmount = ' + os.environ['AUTO_UNMOUNT'] + '\n')
def wait_for(predicate, message):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        result = predicate()
        if result: return result
        time.sleep(.05)
    raise AssertionError(message)
def call(method, *args):
    result = subprocess.run(['gdbus', 'call', '--session', '--dest', 'org.mdma.Importer1',
        '--object-path', '/org/mdma/Importer1', '--method', 'org.mdma.Importer1.' + method,
        '1', *args], capture_output=True, text=True, timeout=3)
    if result.returncode: return None
    return ast.literal_eval(result.stdout.strip())[0]
def read_lines(name):
    try:
        with open(os.path.join(root, name)) as f: return [json.loads(line) for line in f]
    except FileNotFoundError: return []
env = dict(os.environ, MDMA_UDISKS_SERVE='1')
fixture = subprocess.Popen([sys.executable, '-m', 'tests.udisks_dbus_fixture'], env=env)
daemon = None
try:
    wait_for(lambda: os.path.exists(os.path.join(root, 'ready')), 'fixture not ready')
    daemon = subprocess.Popen([sys.executable, '-c', 'import os; from mdma.service_dbus import run_daemon; run_daemon(os.environ["FIXTURE_CONTROL"] + "/config.toml")'])
    wait_for(lambda: call('ListDevices'), 'daemon not ready')
    if scenario == 'auto_burst':
        def auto_job():
            value = call('ListJobs')
            jobs = json.loads(value)['jobs'] if value else []
            assert len(jobs) <= 1, jobs
            return jobs[0]['job_id'] if jobs else None
        job = wait_for(auto_job, 'automatic start failed')
        wait_for(lambda: os.path.exists(os.path.join(root, 'worker-blocked')), 'worker did not block')
        for _ in range(3):
            open(os.path.join(root, 'burst'), 'w').close()
            wait_for(lambda: not os.path.exists(os.path.join(root, 'burst')), 'burst not emitted')
            time.sleep(.7)
            assert auto_job() == job
        open(os.path.join(root, 'worker-release'), 'w').close()
    else:
        job = wait_for(lambda: call('StartImport', CARD, 'test'), 'start failed')
    dbpath = os.path.join(root, 'mdma', 'state.sqlite3')
    def state():
        with sqlite3.connect(dbpath) as db:
            return db.execute('SELECT outcome,snapshot FROM service_jobs WHERE job_id=?', (job,)).fetchone()
    row = wait_for(lambda: (r if (r := state())[0] in ('completed','failed','waiting','completed_with_issues','incomplete') else None), 'worker did not finish')
    if scenario == 'transfer_failure':
        assert row[0] in ('failed', 'incomplete'), row
        from mdma.service_workers import _identity_state
        def worker_dead():
            with sqlite3.connect(dbpath) as db:
                attempt = db.execute('SELECT boot_id,pid,start_ticks FROM worker_attempts WHERE job_id=?', (job,)).fetchone()
                return attempt and _identity_state(*attempt) == 'dead'
        wait_for(worker_dead, 'failed worker still alive')
        wait_for(lambda: any('did not complete' in n[0] for n in read_lines('notifications')), 'failure notification missing')
        with sqlite3.connect(dbpath) as db:
            groups = db.execute('SELECT state,receipt_path FROM groups WHERE job_id=?', (job,)).fetchall()
            receipts = db.execute('SELECT group_id FROM receipts WHERE job_id=?', (job,)).fetchall()
            transfers = db.execute('SELECT state FROM transfers WHERE job_id=?', (job,)).fetchall()
            assert groups and any(g[0] != 'confirmed' for g in groups), groups
            assert not receipts, receipts
            assert transfers and all(t[0] != 'confirmed' for t in transfers), transfers
            assert not db.execute('SELECT * FROM service_removals WHERE job_id=?', (job,)).fetchall()
        time.sleep(1)
        assert not read_lines('unmounts')
        with sqlite3.connect(dbpath) as db:
            assert not db.execute('SELECT * FROM service_removals WHERE job_id=?', (job,)).fetchall()
    if scenario == 'transfer_failure':
        raise SystemExit(0)
    assert row[0] == 'completed', row
    result = json.loads(row[1])['result']
    assert result['backup_coverage']['selected_media_confirmed'] is True, result
    with sqlite3.connect(dbpath) as db:
        groups = db.execute('SELECT group_id,state,receipt_path,confirmed_at FROM groups WHERE job_id=?', (job,)).fetchall()
        receipts = db.execute('SELECT group_id,receipt_path FROM receipts WHERE job_id=?', (job,)).fetchall()
        assert groups and len(groups) == len(receipts), (groups, receipts)
        assert all(g[1] == 'confirmed' and g[2] and g[3] and (g[0], g[2]) in receipts for g in groups)
    target_files = [os.path.join(directory, name) for directory, _, names in os.walk(target) for name in names]
    contents = []
    for path in target_files:
        with open(path, 'rb') as f: contents.append(f.read())
    assert b'real image bytes' in contents and b'real sidecar bytes' in contents, target_files
    assert all(os.path.isfile(os.path.join(os.fsencode(target), g[2])) for g in groups), groups
    if scenario != 'no_notifications':
        wait_for(lambda: any('Selected media were saved.' in n[1] for n in read_lines('notifications')), 'completion notification missing')
    if scenario == 'unknown':
        assert result['backup_coverage']['whole_card_covered'] is False, result
        assert json.loads(call('GetJob', job))['outcome'] == 'completed_with_issues'
        wait_for(lambda: any('Selected media were saved.' in n[1] and 'Other files may not be backed up.' in n[1] for n in read_lines('notifications')), 'unknown-file warning missing')
    if os.environ['AUTO_UNMOUNT'] == 'true':
        if scenario in ('swap_before_eject', 'restart_intent'):
            wait_for(lambda: os.path.exists(os.path.join(root, 'eject-blocked')), 'eject barrier not reached')
            with sqlite3.connect(dbpath) as db:
                assert db.execute('SELECT status FROM service_removals WHERE job_id=?', (job,)).fetchone() == ('intent',)
            assert not read_lines('unmounts')
            from mdma.service_workers import _identity_state
            from mdma.source_claim import claim_device
            with sqlite3.connect(dbpath) as db:
                attempt = db.execute('SELECT boot_id,pid,start_ticks FROM worker_attempts WHERE job_id=?', (job,)).fetchone()
            assert attempt and _identity_state(*attempt) == 'dead', attempt
            with claim_device(os.stat(source).st_dev):
                pass
            if scenario == 'swap_before_eject':
                open(os.path.join(root, 'swap'), 'w').close()
                open(os.path.join(root, 'burst'), 'w').close()
                wait_for(lambda: not os.path.exists(os.path.join(root, 'burst')), 'swap not applied')
                open(os.path.join(root, 'eject-release'), 'w').close()
                wait_for(lambda: any('The medium could not be unmounted.' in n[1] for n in read_lines('notifications')), 'failed removal notification missing')
                with sqlite3.connect(dbpath) as db:
                    removal = db.execute('SELECT status,result FROM service_removals WHERE job_id=?', (job,)).fetchone()
                    assert removal[0] == 'failed' and 'identity' in json.loads(removal[1])['removal']['error'], removal
                assert not read_lines('unmounts')
            else:
                daemon.terminate(); daemon.wait(timeout=5)
                with claim_device(os.stat(source).st_dev):
                    pass
                daemon = subprocess.Popen([sys.executable, '-c', 'import os; from mdma.service_dbus import run_daemon; run_daemon(os.environ["FIXTURE_CONTROL"] + "/config.toml")'])
                wait_for(lambda: call('ListDevices'), 'restarted daemon not ready')
                wait_for(lambda: any('remove it manually' in n[1] for n in read_lines('notifications')), 'manual action notification missing')
                devices = json.loads(call('ListDevices'))['devices']
                assert devices[0]['removal_state'] == 'uncertain', devices
                assert json.loads(call('GetJob', job))['outcome'] == 'completed'
                time.sleep(1)
                assert not read_lines('unmounts')
                with sqlite3.connect(dbpath) as db:
                    assert db.execute('SELECT status,result FROM service_removals WHERE job_id=?', (job,)).fetchone() == ('intent', None)
            raise SystemExit(0)
        expected = 'The medium could not be unmounted.' if scenario == 'busy' else 'The medium was unmounted.'
        if scenario != 'no_notifications':
            wait_for(lambda: any(expected in n[1] for n in read_lines('notifications')), 'removal notification missing')
        else:
            def removal_finished():
                with sqlite3.connect(dbpath) as db:
                    return db.execute('SELECT status FROM service_removals WHERE job_id=?', (job,)).fetchone() == ('unmounted',)
            wait_for(removal_finished, 'removal without notifications did not finish')
            assert daemon.poll() is None and not read_lines('notifications')
            assert json.loads(call('GetJob', job))['outcome'] == 'completed'
        calls = read_lines('unmounts')
        assert len(calls) == 1, calls
        path, options, attempt, intent, worker_state = calls[0]
        assert path == CARD and options == [{}] and worker_state == 'dead' and intent[0] == 'intent', calls
        identity = json.loads(intent[1])
        assert identity[0] == CARD and identity[4] == 'copied' and identity[3] == os.stat(source).st_dev, identity
        with sqlite3.connect(dbpath) as db:
            removal = db.execute('SELECT status,result FROM service_removals WHERE job_id=?', (job,)).fetchone()
            expected_status = 'failed' if scenario == 'busy' else 'unmounted'
            assert removal[0] == expected_status and json.loads(removal[1])['removal']['status'] == expected_status, removal
            if scenario == 'busy':
                filesystems = json.loads(removal[1])['filesystems']
                assert len(filesystems) == 1 and filesystems[0]['status'] == 'failed' and 'DeviceBusy' in filesystems[0]['error'], filesystems
            assert db.execute('SELECT outcome FROM service_jobs WHERE job_id=?', (job,)).fetchone()[0] == 'completed'
    else:
        time.sleep(1)
        assert not read_lines('unmounts')
        with sqlite3.connect(dbpath) as db:
            assert not db.execute('SELECT * FROM service_removals').fetchall()
            if scenario == 'auto_burst':
                assert db.execute('SELECT count(*) FROM service_jobs').fetchone() == (1,)
finally:
    if scenario == 'auto_burst':
        open(os.path.join(root, 'worker-release'), 'w').close()
    if daemon: daemon.terminate(); daemon.wait(timeout=5)
    fixture.terminate(); fixture.wait(timeout=5)
'''
        for scenario, enabled in (('baseline_off', False), ('baseline_on', True), ('unknown', True), ('busy', True), ('transfer_failure', True), ('swap_before_eject', True), ('restart_intent', True), ('no_notifications', True), ('auto_burst', False)):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                with open(os.path.join(tmp, 'sitecustomize.py'), 'w', encoding='utf8') as f:
                    f.write('''import os\nfrom types import SimpleNamespace\nimport mdma.targets, mdma.state\nmdma.targets.filesystem_type = lambda path: "ext4"\nmdma.state.filesystem_type = lambda path: "ext4"\n_original = os.statvfs\ndef statvfs(path):\n result = _original(path)\n return SimpleNamespace(f_flag=result.f_flag | os.ST_RDONLY) if os.fsdecode(path) == os.environ["FIXTURE_SOURCE"] else result\nos.statvfs = statvfs\n''')
                    if scenario in ('swap_before_eject', 'restart_intent'):
                        f.write('''import time, mdma.removable\n_original_eject = mdma.removable.UDisks.eject\ndef blocked_eject(self, *args, **kwargs):\n root = os.environ["FIXTURE_CONTROL"]\n open(os.path.join(root, "eject-blocked"), "w").close()\n while not os.path.exists(os.path.join(root, "eject-release")): time.sleep(.02)\n return _original_eject(self, *args, **kwargs)\nmdma.removable.UDisks.eject = blocked_eject\n''')
                    if scenario == 'transfer_failure':
                        f.write('''import mdma.jobs\ndef fail_copy(*args, **kwargs):\n raise OSError("injected transfer failure")\nmdma.jobs.copy_verified_file = fail_copy\n''')
                    if scenario == 'auto_burst':
                        f.write('''import time, mdma.removable\n_original_source = mdma.removable.UDisks.source\ndef blocked_source(self, *args, **kwargs):\n root = os.environ["FIXTURE_CONTROL"]\n open(os.path.join(root, "worker-blocked"), "w").close()\n while not os.path.exists(os.path.join(root, "worker-release")): time.sleep(.02)\n return _original_source(self, *args, **kwargs)\nmdma.removable.UDisks.source = blocked_source\n''')
                env = dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp,
                           FIXTURE_CONTROL=tmp, FIXTURE_SOURCE=os.path.join(tmp, 'source'),
                           AUTO_UNMOUNT=str(enabled).lower(), SCENARIO=scenario,
                           FIXTURE_UNMOUNT_BUSY='1' if scenario == 'busy' else '0',
                           FIXTURE_NO_NOTIFICATIONS='1' if scenario == 'no_notifications' else '0', DBUS_SYSTEM_BUS_ADDRESS='',
                           PYTHONPATH=tmp + os.pathsep + os.path.abspath('src') + os.pathsep + os.path.abspath('.'),
                           WIRE_HARNESS=harness)
                wrapper = "import os; os.environ['DBUS_SYSTEM_BUS_ADDRESS']=os.environ['DBUS_SESSION_BUS_ADDRESS']; exec(os.environ['WIRE_HARNESS'])"
                result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', wrapper],
                                        env=env, capture_output=True, text=True, timeout=50)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_real_workers_wait_for_missing_target_and_ssh_identity(self):
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('private D-Bus tools unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        from tests.ssh_fixture import TemporarySshServer, SshServerUnavailable
        harness = r'''
import ast, json, os, subprocess, sys, time
from tests.test_removable import CARD
root = os.environ['FIXTURE_CONTROL']
source = os.environ['FIXTURE_SOURCE']
os.makedirs(os.path.join(source, 'DCIM'))
with open(os.path.join(source, 'DCIM', 'A.JPG'), 'wb') as f: f.write(b'media')
with open(os.path.join(root, 'config.toml'), 'w') as f: f.write(os.environ['PROFILE'])
def call(method, *args):
    return subprocess.run(['gdbus', 'call', '--session', '--dest', 'org.mdma.Importer1',
        '--object-path', '/org/mdma/Importer1', '--method', 'org.mdma.Importer1.' + method,
        '1', *args], capture_output=True, text=True, timeout=3)
def value(result):
    assert result.returncode == 0, result.stderr
    return ast.literal_eval(result.stdout.strip())[0]
def wait_for(fn):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        result = fn()
        if result: return result
        time.sleep(.05)
    raise AssertionError('timed out waiting for daemon or worker')
fixture = subprocess.Popen([sys.executable, '-m', 'tests.udisks_dbus_fixture'], env=dict(os.environ, MDMA_UDISKS_SERVE='1'))
daemon = None
try:
    wait_for(lambda: os.path.exists(os.path.join(root, 'ready')))
    daemon = subprocess.Popen([sys.executable, '-c', 'import os; from mdma.service_dbus import run_daemon; run_daemon(os.environ["FIXTURE_CONTROL"] + "/config.toml")'])
    wait_for(lambda: call('ListDevices').returncode == 0)
    job = value(call('StartImport', CARD, 'test'))
    def waiting():
        result = call('GetJob', job)
        if result.returncode: return None
        snapshot = json.loads(value(result))
        return snapshot if snapshot['outcome'] in ('waiting', 'failed') else None
    snapshot = wait_for(waiting)
    assert snapshot['outcome'] == 'waiting', snapshot
    assert snapshot['backend_errors'][0]['code'] == os.environ['EXPECTED_CODE'], snapshot
    assert snapshot['backend_errors'][0]['retryable'] is True, snapshot
    assert 'secret-fixture' not in json.dumps(snapshot), snapshot
    assert json.loads(value(call('ListJobs')))['jobs'], 'control interface unresponsive'
    assert json.loads(value(call('ListDevices')))['devices'], 'device control unresponsive'
finally:
    if daemon: daemon.terminate(); daemon.wait(timeout=5)
    fixture.terminate(); fixture.wait(timeout=5)
'''
        for scenario in ('local', 'ssh'):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                context = None
                try:
                    if scenario == 'ssh':
                        try:
                            context = TemporarySshServer()
                            server = context.__enter__()
                        except SshServerUnavailable as exc:
                            self.skipTest(str(exc))
                        ssh_config = os.path.join(tmp, 'ssh_config')
                        with open(ssh_config, 'w', encoding='utf8') as f:
                            f.write(f'Host mdma-worker\n HostName {server.host}\n Port {server.port}\n User {server.user}\n IdentityFile {tmp}/secret-fixture-missing-key\n IdentitiesOnly yes\n UserKnownHostsFile {server.known_hosts}\n GlobalKnownHostsFile /dev/null\n')
                        bindir = os.path.join(tmp, 'bin')
                        os.mkdir(bindir)
                        import shlex
                        with open(os.path.join(bindir, 'ssh'), 'w', encoding='utf8') as f:
                            f.write('#!/bin/sh\nexec ' + shlex.quote(shutil.which('ssh')) + ' -F ' + shlex.quote(ssh_config) + ' "$@"\n')
                        os.chmod(os.path.join(bindir, 'ssh'), 0o755)
                        target = f'kind = "ssh"\nroot = "{server.root}"\nhost = "mdma-worker"\nport = {server.port}\n'
                    else:
                        bindir = tmp
                        target = f'kind = "local"\nroot = "{tmp}/secret-fixture-missing-target"\n'
                    with open(os.path.join(tmp, 'sitecustomize.py'), 'w', encoding='utf8') as f:
                        f.write('''import os
from types import SimpleNamespace
_real = os.statvfs
def statvfs(path):
 result = _real(path)
 return SimpleNamespace(f_flag=result.f_flag | os.ST_RDONLY) if os.fsdecode(path) == os.environ["FIXTURE_SOURCE"] else result
os.statvfs = statvfs
''')
                    profile = 'version = 1\n[profiles.test.target]\n' + target + '[profiles.test.device]\nfilesystem_uuid = "copied"\nauto_import = false\n'
                    env = dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp, FIXTURE_CONTROL=tmp,
                               FIXTURE_SOURCE=os.path.join(tmp, 'source'), PROFILE=profile,
                               EXPECTED_CODE='target_unavailable' if scenario == 'local' else 'ssh_connection_unavailable',
                               SSH_AUTH_SOCK='', PATH=bindir + os.pathsep + os.environ['PATH'],
                               PYTHONPATH=tmp + os.pathsep + os.path.abspath('src') + os.pathsep + os.path.abspath('.'),
                               WIRE_HARNESS=harness)
                    wrapper = "import os; os.environ['DBUS_SYSTEM_BUS_ADDRESS']=os.environ['DBUS_SESSION_BUS_ADDRESS']; exec(os.environ['WIRE_HARNESS'])"
                    result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', wrapper], env=env,
                                            capture_output=True, text=True, timeout=40)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                finally:
                    if context and context.server and context.server.process:
                        context.__exit__(None, None, None)

    def test_blocked_discovery_reconnect_and_version_errors(self):
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('private D-Bus tools unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        harness = r'''
import ast, json, os, subprocess, sys, time
from dataclasses import asdict
from mdma.removable import UDisks
from mdma.state import StateStore
from mdma.service_workers import _source_identity
from tests.test_removable import FakeTransport
root = os.environ['FIXTURE_CONTROL']
config = os.path.join(root, 'config.toml')
with open(config, 'w') as f:
    f.write('version = 1\n[profiles.manual.target]\nkind = "local"\nroot = "/tmp/mdma-test-target"\n'
            '[profiles.manual.device]\nfilesystem_uuid = "copied"\nauto_import = false\n'
            '[profiles.auto1.target]\nkind = "local"\nroot = "/tmp/mdma-test-target"\n'
            '[profiles.auto1.device]\nfilesystem_uuid = "copied"\nauto_import = true\n'
            '[profiles.auto2.target]\nkind = "local"\nroot = "/tmp/mdma-test-target"\n'
            '[profiles.auto2.device]\nfilesystem_uuid = "copied"\nauto_import = true\n')
with StateStore().transaction() as db:
    db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,sequence,snapshot,current_attempt) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               ('persisted','insert','test','{}',99999,'key','completed','target_verification',7,
                json.dumps({'verified_bytes':123, 'total_bytes':None}), ''))
    identity = _source_identity(asdict(UDisks(FakeTransport()).devices()[0]))
    db.execute('INSERT INTO service_removals(job_id,identity,status,result) VALUES (?,?,?,?)',
               ('persisted', json.dumps(identity, separators=(',', ':')), 'unmounted', '{}'))
def marker(name): return os.path.join(root, name)
def touch(name): open(marker(name), 'w').close()
def wait_for(predicate, message):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if predicate(): return
        time.sleep(.03)
    raise AssertionError(message)
base = ['gdbus', 'call', '--session', '--dest', 'org.mdma.Importer1', '--object-path', '/org/mdma/Importer1', '--method']
def call(method, *args):
    return subprocess.run(base + ['org.mdma.Importer1.' + method] + list(args), capture_output=True, text=True, timeout=2)
def ok(method, *args):
    result = call(method, *args)
    assert result.returncode == 0, (method, result.stderr)
    return json.loads(ast.literal_eval(result.stdout.strip())[0])
def error(name, method, *args):
    result = call(method, *args)
    assert result.returncode != 0 and ('org.mdma.Importer1.Error.' + name) in result.stderr, (method, result.stderr)
touch('block')
env = dict(os.environ, MDMA_UDISKS_SERVE='1')
fixture = subprocess.Popen([sys.executable, '-m', 'tests.udisks_dbus_fixture'], env=env)
daemon = None
try:
    wait_for(lambda: os.path.exists(marker('ready')), 'fixture did not start')
    daemon = subprocess.Popen([sys.executable, '-c', 'import os; from mdma.service_dbus import run_daemon; run_daemon(os.environ["FIXTURE_CONTROL"] + "/config.toml")'])
    wait_for(lambda: os.path.exists(marker('blocked')), 'GetManagedObjects was not blocked')
    wait_for(lambda: call('ListJobs', '1').returncode == 0, 'daemon not responsive')
    job = ok('GetJob', '1', 'persisted')
    assert job['sequence'] >= 7 and job['phase'] == 'target_verification', job
    assert job['verified_bytes'] == 123 and job['total_bytes'] is None, job
    error('InvalidRequest', 'Cancel', '1', 'persisted')
    for method, args in [('ListDevices', ()), ('StartImport', ('/missing', 'missing')), ('Eject', ('/missing',))]:
        error('Unavailable', method, '1', *args)
    for method, args in [('ListDevices', ()), ('ListJobs', ()), ('GetJob', ('missing',)),
                         ('StartImport', ('/missing', 'missing')), ('Cancel', ('missing',)),
                         ('Resume', ('missing',)), ('Eject', ('/missing',))]:
        error('UnsupportedVersion', method, '2', *args)
    os.unlink(marker('block'))
    wait_for(lambda: call('ListDevices', '1').returncode == 0, 'discovery did not recover')
    devices = ok('ListDevices', '1')['devices']
    assert len(devices) == 1, devices
    assert devices[0]['removal_state'] == 'unmounted', devices
    wait_for(lambda: ok('ListDevices', '1')['devices'][0]['automation_error'] is not None,
             'ambiguous automation error not surfaced')
    automation_error = ok('ListDevices', '1')['devices'][0]['automation_error']
    assert automation_error == {'code': 'profile_configuration',
                                'message': 'Automatic profile configuration is invalid.'}, automation_error
    def automation_notices():
        try:
            with open(marker('notifications')) as log:
                return [json.loads(line) for line in log if 'Automatic media import' in line]
        except FileNotFoundError:
            return []
    wait_for(lambda: len(automation_notices()) == 1, 'ambiguity notification missing')
    time.sleep(.7)
    assert len(automation_notices()) == 1, automation_notices()
    assert len(ok('ListJobs', '1')['jobs']) == 1
    error('InvalidRequest', 'GetJob', '1', 'missing')
    error('InvalidRequest', 'Resume', '1', 'persisted')
    error('InvalidRequest', 'StartImport', '1', '/missing', 'missing')
    error('InvalidRequest', 'StartImport', '1', devices[0]['device_id'], 'missing')
    # A new gdbus process per call is a disconnected client reconnecting to
    # the daemon; persisted progress must not depend on receiving signals.
    baseline = ok('GetJob', '1', 'persisted')['sequence']
    assert baseline >= 7
    touch('block'); touch('swap'); touch('burst')
    wait_for(lambda: not os.path.exists(marker('burst')), 'burst not emitted')
    os.unlink(marker('blocked'))
    wait_for(lambda: os.path.exists(marker('blocked')), 'hotplug discovery did not block')
    assert ok('GetJob', '1', 'persisted')['sequence'] == baseline
    assert len(ok('ListJobs', '1')['jobs']) == 1
    error('InvalidRequest', 'Cancel', '1', 'persisted')
    os.unlink(marker('block'))
    wait_for(lambda: call('ListDevices', '1').returncode == 0, 'hotplug did not recover')
    assert ok('ListDevices', '1')['devices'][0]['removal_state'] == 'unknown'
    wait_for(lambda: ok('ListDevices', '1')['devices'][0]['automation_error'] is not None,
             'ambiguous automation error not restored after swap')
    assert len(ok('ListJobs', '1')['jobs']) == 1
    # A real signal subscriber disconnects, misses a committed update, then
    # recovers the authoritative sequence and indeterminate hash progress.
    from gi.repository import Gio, GLib
    import sqlite3
    receiver = Gio.DBusConnection.new_for_address_sync(os.environ['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    seen = []
    def subscribe():
        subscription = receiver.signal_subscribe(None, 'org.mdma.Importer1', 'JobChanged',
            '/org/mdma/Importer1', None, Gio.DBusSignalFlags.NONE,
            lambda conn, sender, path, interface, signal, params: seen.append(params.unpack()))
        receiver.flush_sync(None)
        return subscription
    def publish(sequence):
        with sqlite3.connect(os.path.join(root, 'mdma', 'state.sqlite3')) as db:
            event = json.loads(db.execute('SELECT snapshot FROM service_jobs WHERE job_id=?', ('persisted',)).fetchone()[0])
            event.update(sequence=sequence, phase='target_verification', outcome='completed',
                         phase_bytes_completed=sequence, phase_bytes_total=None)
            db.execute('UPDATE service_jobs SET sequence=?,snapshot=? WHERE job_id=?',
                       (sequence, json.dumps(event), 'persisted'))
            db.execute('INSERT INTO service_events(job_id,sequence,snapshot) VALUES (?,?,?)',
                       ('persisted', sequence, json.dumps(event)))
    def got(sequence):
        context = GLib.MainContext.default()
        while context.pending(): context.iteration(False)
        return any(item[1] == 'persisted' and item[2] == sequence for item in seen)
    subscription = subscribe()
    baseline = ok('GetJob', '1', 'persisted')['sequence']
    publish(baseline + 1)
    wait_for(lambda: got(baseline + 1), 'subscribed client did not receive progress')
    receiver.signal_unsubscribe(subscription)
    publish(baseline + 2)
    recovered = ok('GetJob', '1', 'persisted')
    assert recovered['sequence'] == baseline + 2 and recovered['phase_bytes_total'] is None, recovered
    assert recovered['phase_bytes_completed'] == baseline + 2, recovered
    subscription = subscribe()
    publish(baseline + 3)
    wait_for(lambda: got(baseline + 3), 'reconnected client did not receive progress')
    receiver.signal_unsubscribe(subscription)
    receiver.close_sync(None)
    # Opt-out profile remains manually selectable. Read immediately through
    # fresh client connections, without relying on the periodic tick.
    started = call('StartImport', '1', devices[0]['device_id'], 'manual')
    assert started.returncode == 0, started.stderr
    job_id = ast.literal_eval(started.stdout.strip())[0]
    assert ok('GetJob', '1', job_id)['job_id'] == job_id
    assert job_id in [job['job_id'] for job in ok('ListJobs', '1')['jobs']]
    wait_for(lambda: os.path.exists(marker('worker-blocked')), 'worker did not reach source barrier')
    error('Busy', 'StartImport', '1', devices[0]['device_id'], 'manual')
    error('Busy', 'Eject', '1', devices[0]['device_id'])
    # Hold the wire-level discovery reply while the actual worker remains alive.
    # Cancellation and snapshots must not depend on that reply or release its slot.
    touch('block'); touch('burst')
    wait_for(lambda: not os.path.exists(marker('burst')), 'active-job burst not emitted')
    if os.path.exists(marker('blocked')): os.unlink(marker('blocked'))
    wait_for(lambda: os.path.exists(marker('blocked')), 'active-job discovery did not block')
    assert job_id in [job['job_id'] for job in ok('ListJobs', '1')['jobs']]
    assert ok('GetJob', '1', job_id)['job_id'] == job_id
    cancelled = ok('Cancel', '1', job_id)
    assert cancelled['outcome'] == 'cancellation_pending', cancelled
    error('Unavailable', 'StartImport', '1', devices[0]['device_id'], 'manual')
    error('Unavailable', 'Eject', '1', devices[0]['device_id'])
    assert ok('GetJob', '1', job_id)['outcome'] == 'cancellation_pending'
    os.unlink(marker('block'))
    touch('worker-release')
    wait_for(lambda: ok('GetJob', '1', job_id)['outcome'] == 'cancelled',
             'cancelled worker did not exit')
    daemon.terminate(); daemon.wait(timeout=5)
    daemon = subprocess.Popen([sys.executable, '-c', 'import os; from mdma.service_dbus import run_daemon; run_daemon(os.environ["FIXTURE_CONTROL"] + "/config.toml")'])
    wait_for(lambda: call('ListDevices', '1').returncode == 0, 'restart did not recover')
    assert ok('GetJob', '1', job_id)['outcome'] == 'cancelled'
    time.sleep(.7)
    assert ok('GetJob', '1', job_id)['outcome'] == 'cancelled'
    resumed = call('Resume', '1', job_id)
    assert resumed.returncode == 0, resumed.stderr
    assert ast.literal_eval(resumed.stdout.strip())[0] == job_id
finally:
    touch('worker-release')
    if os.path.exists(marker('block')): os.unlink(marker('block'))
    if daemon:
        daemon.terminate(); daemon.wait(timeout=5)
    fixture.terminate(); fixture.wait(timeout=5)
'''
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, 'sitecustomize.py'), 'w', encoding='utf8') as fixture:
                fixture.write('''import os, time\nimport mdma.removable\n_original_source = mdma.removable.UDisks.source\ndef blocked_source(self, *args, **kwargs):\n root = os.environ["FIXTURE_CONTROL"]\n open(os.path.join(root, "worker-blocked"), "w").close()\n while not os.path.exists(os.path.join(root, "worker-release")): time.sleep(.02)\n return _original_source(self, *args, **kwargs)\nmdma.removable.UDisks.source = blocked_source\n''')
            env = dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp,
                       FIXTURE_CONTROL=tmp, FIXTURE_NOTIFICATIONS='1', DBUS_SYSTEM_BUS_ADDRESS='',
                       PYTHONPATH=tmp + os.pathsep + os.path.abspath('src') + os.pathsep + os.path.abspath('.'))
            # GioTransport must use the same private bus, never the host bus.
            wrapper = "import os,runpy; os.environ['DBUS_SYSTEM_BUS_ADDRESS']=os.environ['DBUS_SESSION_BUS_ADDRESS']; exec(os.environ['WIRE_HARNESS'])"
            env['WIRE_HARNESS'] = harness
            result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', wrapper],
                                    env=env, capture_output=True, text=True, timeout=35)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_manual_removal_signals_and_reconnect(self):
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('private D-Bus tools unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        harness = r'''
import ast, json, os, subprocess, sys, time
from gi.repository import Gio, GLib
from tests.test_removable import CARD
root = os.environ['FIXTURE_CONTROL']
def marker(name): return os.path.join(root, name)
def touch(name): open(marker(name), 'w').close()
def wait(predicate):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        while GLib.MainContext.default().pending(): GLib.MainContext.default().iteration(False)
        value = predicate()
        if value: return value
        time.sleep(.03)
    raise AssertionError('timed out')
base = ['gdbus', 'call', '--session', '--dest', 'org.mdma.Importer1', '--object-path', '/org/mdma/Importer1', '--method']
def call(method, *args):
    return subprocess.run(base + ['org.mdma.Importer1.' + method, '1', *args], capture_output=True, text=True, timeout=3)
def devices():
    r = call('ListDevices')
    return json.loads(ast.literal_eval(r.stdout)[0])['devices'] if r.returncode == 0 else []
fixture = subprocess.Popen([sys.executable, '-m', 'tests.udisks_dbus_fixture'], env=dict(os.environ, MDMA_UDISKS_SERVE='1'))
daemon = None
try:
    wait(lambda: os.path.exists(marker('ready')))
    def start():
        return subprocess.Popen([sys.executable, '-c', 'from mdma.service_dbus import run_daemon; run_daemon()'])
    daemon = start()
    wait(devices)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    seen = []
    bus.signal_subscribe(None, 'org.mdma.Importer1', 'DevicesChanged', '/org/mdma/Importer1', None,
                         Gio.DBusSignalFlags.NONE, lambda c,s,p,i,n,v: seen.append(json.loads(v.unpack()[1])))
    bus.flush_sync(None)
    eject = subprocess.Popen(base + ['org.mdma.Importer1.Eject', '1', CARD], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wait(lambda: os.path.exists(marker('eject-blocked')))
    wait(lambda: any(d['devices'] and d['devices'][0]['removal_state'] == 'uncertain' for d in seen))
    assert devices()[0]['removal_state'] == 'uncertain'
    expected = os.environ['EXPECTED']
    if expected == 'uncertain':
        daemon.terminate(); daemon.wait(timeout=5)
        eject.communicate(timeout=5)
    else:
        touch('eject-release')
        out, err = eject.communicate(timeout=5)
        if expected == 'error':
            assert eject.returncode != 0 and 'Error.Unavailable' in err and 'private' not in err, err
            expected = 'failed'
        else:
            assert eject.returncode == 0, err
            result = json.loads(ast.literal_eval(out)[0])
            assert result['removal']['status'] == expected, result
        wait(lambda: devices() and devices()[0]['removal_state'] == expected)
        wait(lambda: any(d['devices'] and d['devices'][0]['removal_state'] == expected for d in seen))
        daemon.terminate(); daemon.wait(timeout=5)
    daemon = start()
    wait(lambda: devices() and devices()[0]['removal_state'] == expected)
    touch('swap'); touch('burst')
    wait(lambda: not os.path.exists(marker('burst')))
    wait(lambda: devices() and devices()[0]['removal_state'] == 'unknown')
finally:
    touch('eject-release')
    if daemon: daemon.terminate(); daemon.wait(timeout=5)
    fixture.terminate(); fixture.wait(timeout=5)
'''
        for expected in ('unmounted', 'failed', 'uncertain', 'error'):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                with open(os.path.join(tmp, 'sitecustomize.py'), 'w', encoding='utf8') as f:
                    f.write('''import os, time, mdma.removable\ndef eject(self, *args, **kwargs):\n root = os.environ["FIXTURE_CONTROL"]\n open(os.path.join(root, "eject-blocked"), "w").close()\n while not os.path.exists(os.path.join(root, "eject-release")): time.sleep(.02)\n status = os.environ["EXPECTED"]\n if status == "error": raise mdma.removable.DeviceError("private failure")\n return {"removal": {"status": status, "ready": status == "unmounted"}, "filesystems": []}\nmdma.removable.UDisks.eject = eject\n''')
                env = dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp,
                           FIXTURE_CONTROL=tmp, EXPECTED=expected, DBUS_SYSTEM_BUS_ADDRESS='',
                           PYTHONPATH=tmp + os.pathsep + os.path.abspath('src') + os.pathsep + os.path.abspath('.'),
                           WIRE_HARNESS=harness)
                wrapper = "import os; os.environ['DBUS_SYSTEM_BUS_ADDRESS']=os.environ['DBUS_SESSION_BUS_ADDRESS']; exec(os.environ['WIRE_HARNESS'])"
                result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', wrapper],
                                        env=env, capture_output=True, text=True, timeout=35)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
