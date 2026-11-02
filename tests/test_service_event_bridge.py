"""Private session-bus coverage for journal wakeups and signal replay."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest


class PrivateBusBridgeTests(unittest.TestCase):
    def test_signal_replay_throttle_and_lost_wakeup(self):
        if not shutil.which('dbus-run-session'):
            self.skipTest('dbus-run-session unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        code = r'''
import json, os, tempfile, time
from types import SimpleNamespace
from gi.repository import Gio, GLib
from mdma.state import StateStore
from mdma.service_workers import ServiceWorkerManager, _transition
from mdma.service_dbus import WorkerEventBridge, BUS, PATH, job_snapshot

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
seen = []
bus.signal_subscribe(None, BUS, 'JobChanged', PATH, None, Gio.DBusSignalFlags.NONE,
    lambda conn, sender, path, interface, signal, params: seen.append(params.unpack()))
bus.flush_sync(None)
context = GLib.MainContext.default()
def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while context.pending(): context.iteration(False)
        time.sleep(.002)

with tempfile.TemporaryDirectory() as root:
    store = StateStore(os.path.join(root, 'state'))
    manager = ServiceWorkerManager(store)
    with store.transaction() as db:
        db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)", ('job','i','p','{}',1,'key','prepared','prepared','a'))
        _transition(db, 'job', 'a', 'prepared', force=True)
    read, write = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    manager._readers[read] = 'a'
    controller = SimpleNamespace(store=store, manager=manager, _rows=[])
    adapter = SimpleNamespace(_snapshot=job_snapshot)
    def emit(job, seq, snapshot):
        bus.emit_signal(None, PATH, BUS, 'JobChanged', GLib.Variant('(usts)', (1,job,seq,snapshot)))
    bridge = WorkerEventBridge(controller, adapter, GLib, emit, lambda row: None)
    bridge.sync()
    pump(.1)
    seen.clear()
    with store.transaction() as db:
        _transition(db, 'job', 'a', 'running')
        _transition(db, 'job', 'a', 'waiting')
    os.write(write, b'x')
    pump(.12)
    assert [x[2] for x in seen] == [2, 3], seen
    assert [json.loads(x[3])['outcome'] for x in seen] == ['running', 'waiting'], seen
    seen.clear()
    with store.transaction() as db:
        for seq in range(4, 9):
            event = {'sequence':seq, 'phase':'waiting', 'outcome':'waiting', 'files_completed':seq}
            db.execute('UPDATE service_jobs SET sequence=?,snapshot=? WHERE job_id=?', (seq,json.dumps(event),'job'))
            db.execute('INSERT INTO service_events(job_id,sequence,snapshot) VALUES (?,?,?)', ('job',seq,json.dumps(event)))
    os.write(write, b'x')
    pump(.1)
    assert len(seen) == 1, seen
    pump(.25)
    assert [x[2] for x in seen] == [4, 8], seen
    # Closing the channel cannot lose committed journal data; reconciliation replays it.
    os.close(write)
    pump(.1)
    assert not manager.reader_fds()
    with store.transaction() as db:
        _transition(db, 'job', 'a', 'failed')
    bridge.sync()
    pump(.1)
    assert seen[-1][2] == 9 and json.loads(seen[-1][3])['outcome'] == 'failed', seen
    assert controller._rows[0]['sequence'] == 9
    bridge.close()
'''
        result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', code],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_terminal_worker_exit_is_published_on_private_bus(self):
        if not shutil.which('dbus-run-session'):
            self.skipTest('dbus-run-session unavailable')
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest('PyGObject unavailable')
        code = r'''
import json, os, tempfile, time
from unittest.mock import patch
from gi.repository import Gio, GLib
from mdma.state import StateStore
from mdma.service_controller import ServiceConfig, ServiceController
from mdma.service_dbus import SessionAdapter, WorkerEventBridge, BUS, PATH
from mdma.service_workers import _identity, _transition
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
seen = []
bus.signal_subscribe(None, BUS, 'JobChanged', PATH, None, Gio.DBusSignalFlags.NONE,
    lambda c,s,p,i,n,v: seen.append(v.unpack()))
bus.flush_sync(None)
def pump():
    end = time.monotonic() + .1
    while time.monotonic() < end:
        while GLib.MainContext.default().pending(): GLib.MainContext.default().iteration(False)
        time.sleep(.002)
with tempfile.TemporaryDirectory() as root:
    store = StateStore(os.path.join(root, 'state'))
    controller = ServiceController(ServiceConfig(concurrency=1), store, None, devices=lambda: [])
    boot, ticks, _ = _identity(os.getpid())
    with store.transaction() as db:
        db.execute("INSERT INTO service_jobs(job_id,insertion_id,profile,request,device_number,claim_key,outcome,phase,current_attempt) VALUES (?,?,?,?,?,?,?,?,?)", ('job','i','p','{}',1,'key','waiting','waiting','a'))
        db.execute("INSERT INTO worker_attempts VALUES (?,?,?,?,?,?,?)", ('a','job',boot,os.getpid(),ticks,'key','finished'))
        _transition(db, 'job', 'a', 'waiting', force=True)
    adapter = SessionAdapter(controller, lambda: [])
    bridge = WorkerEventBridge(controller, adapter, GLib,
        lambda job, seq, snap: bus.emit_signal(None, PATH, BUS, 'JobChanged', GLib.Variant('(usts)', (1,job,seq,snap))), lambda row: None)
    with patch('mdma.service_workers._claim_free', return_value=True), patch('mdma.service_dbus._claim_free', return_value=True):
        controller._rows = controller.manager.poll()
        bridge.replay(); pump()
        before = json.loads(seen[-1][3])
        assert before['worker_state'] == 'running' and not before['actions']['resume']['allowed'], before
        with patch('mdma.service_workers._identity_state', return_value='dead'), patch('mdma.service_dbus._identity_state', return_value='dead'):
            controller._rows = controller.manager.poll()
            bridge.replay(); pump()
            after = json.loads(seen[-1][3])
            assert after['sequence'] > before['sequence'] and after['worker_state'] == 'stopped', after
            assert after['actions']['resume']['allowed'], after
            recovered = json.loads(adapter.call('GetJob', 1, 'job'))
            assert recovered == after, (recovered, after)
            controller._rows = controller.manager.poll(); bridge.replay(); pump()
            assert json.loads(adapter.call('GetJob', 1, 'job'))['sequence'] == after['sequence']
            # External ownership and manual removal guards are journalled too;
            # the signal payload is the same snapshot a reconnecting client reads.
            with patch('mdma.service_dbus._claim_free', return_value=False):
                bridge.replay(); pump()
                claimed = json.loads(adapter.call('GetJob', 1, 'job'))
                assert claimed['sequence'] > after['sequence'] and not claimed['actions']['resume']['allowed'], claimed
                assert json.loads(seen[-1][3]) == claimed
            bridge.replay(); pump()
            released = json.loads(adapter.call('GetJob', 1, 'job'))
            assert released['sequence'] > claimed['sequence'] and released['actions']['resume']['allowed'], released
            adapter.removal_pending = lambda: True
            bridge.replay(); pump()
            removal = json.loads(adapter.call('GetJob', 1, 'job'))
            assert removal['sequence'] > released['sequence'] and not removal['actions']['resume']['allowed'], removal
            assert json.loads(seen[-1][3]) == removal
            adapter.removal_pending = lambda: False
            bridge.replay(); pump()
            assert json.loads(adapter.call('GetJob', 1, 'job'))['actions']['resume']['allowed']
    bridge.close()
'''
        result = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', code],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
