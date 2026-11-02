"""Private UDisks wire-contract fixture, executed with the Gio interpreter.

This simulates D-Bus replies only. It never mounts a filesystem or opens a
host bus and cannot supply real UDisks/Polkit/hardware acceptance evidence.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from mdma.removable import (  # noqa: E402
    BLOCK,
    BUS_NAME,
    DRIVE,
    FILESYSTEM,
    ROOT,
    GioTransport,
    UDisks,
)
from mdma.source_claim import claim_device  # noqa: E402
from mdma.sourceio import SourceChangedError  # noqa: E402
from tests.test_removable import CARD, READER, snapshot  # noqa: E402

XML = f"""<node>
<interface name="org.freedesktop.DBus.ObjectManager">
  <method name="GetManagedObjects"><arg type="a{{oa{{sa{{sv}}}}}}" direction="out"/></method>
</interface>
<interface name="{FILESYSTEM}">
  <method name="Mount"><arg type="a{{sv}}" direction="in"/><arg type="s" direction="out"/></method>
  <method name="Unmount"><arg type="a{{sv}}" direction="in"/></method>
</interface>
</node>"""


def run():
    # dbus-run-session supplies the sole address. GioTransport's SYSTEM bus is
    # redirected to that private socket; inherited host addresses are removed
    # by the parent test before launching the wrapper.
    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = address
    service = Gio.DBusConnection.new_for_address_sync(
        address,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,
        None,
    )
    service.call_sync(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "RequestName",
        GLib.Variant("(su)", (BUS_NAME, 0)),
        None,
        Gio.DBusCallFlags.NONE,
        5000,
        None,
    )
    objects = snapshot()
    calls = []
    denied = {}
    types = {
        "Drive": "o",
        "Device": "ay",
        "DeviceNumber": "t",
        "Size": "t",
        "TimeMediaDetected": "t",
        "TimeDetected": "t",
        "Removable": "b",
        "HintIgnore": "b",
        "MountPoints": "aay",
    }

    def method(_connection, _sender, path, interface, name, parameters, invocation):
        if name == "GetManagedObjects":
            typed = {
                obj: {
                    iface: {
                        key: GLib.Variant(types.get(key, "s"), value)
                        for key, value in props.items()
                    }
                    for iface, props in interfaces.items()
                }
                for obj, interfaces in objects.items()
            }
            invocation.return_value(GLib.Variant("(a{oa{sa{sv}}})", (typed,)))
            return
        options = parameters.unpack()[0]
        calls.append((path, name, options))
        if name in denied:
            invocation.return_dbus_error(BUS_NAME + ".Error." + denied[name], "fixture denial")
        elif name == "Mount":
            objects[path][FILESYSTEM]["MountPoints"] = [b"/media/card\0"]
            invocation.return_value(GLib.Variant("(s)", ("/media/card",)))
        elif name == "Unmount":
            objects[path][FILESYSTEM]["MountPoints"] = []
            invocation.return_value(GLib.Variant("()", ()))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", name)

    info = Gio.DBusNodeInfo.new_for_xml(XML)
    registrations = [service.register_object(ROOT, info.interfaces[0], method, None, None)]
    for path in (CARD, CARD + "2", CARD + "3"):
        registrations.append(service.register_object(path, info.interfaces[1], method, None, None))
    loop = GLib.MainLoop()
    thread = threading.Thread(target=loop.run, daemon=True)
    thread.start()
    passed = []
    try:
        adapter = UDisks(GioTransport())
        assert adapter.devices()[0].reader == READER
        passed.append("nonremovable-usb")
        objects[CARD + "2"] = copy.deepcopy(objects[CARD])
        objects[CARD + "2"][BLOCK]["DeviceNumber"] = 2050
        assert len(adapter.devices()) == 2
        try:
            adapter.select(READER)
        except OSError as exc:
            assert "multiple filesystems" in str(exc)
        else:
            raise AssertionError("ambiguous reader was accepted")
        passed.append("duplicate-uuid-and-multiple-filesystems")
        assert adapter.source(CARD)[2] is False
        assert not calls
        objects[CARD][FILESYSTEM]["MountPoints"] = []
        with patch("mdma.removable.os.statvfs", return_value=SimpleNamespace(f_flag=os.ST_RDONLY)):
            assert adapter.source(CARD)[2] is True
        assert calls[-1] == (CARD, "Mount", {"options": "ro"})
        objects[CARD][FILESYSTEM]["MountPoints"] = []
        denied["Mount"] = "NotAuthorized"
        count = len(calls)
        try:
            adapter.source(CARD)
        except OSError as exc:
            assert "NotAuthorized" in str(exc)
        else:
            raise AssertionError("denied mount succeeded")
        assert len(calls) == count + 1
        denied.clear()
        passed.append("readonly-preserved-mount-and-denial")
        with tempfile.TemporaryDirectory() as source:
            objects[CARD][BLOCK]["DeviceNumber"] = os.stat(source).st_dev
            objects[CARD][FILESYSTEM]["MountPoints"] = [os.fsencode(source)]
            observation = adapter.observation(adapter.select(CARD), source, False)
            guard = adapter.guard(observation)
            guard()
            objects[READER][DRIVE]["TimeMediaDetected"] += 1
            try:
                guard()
            except SourceChangedError:
                pass
            else:
                raise AssertionError("card swap was missed")
        passed.append("card-swap-generation")
        objects[CARD][BLOCK]["DeviceNumber"] = 2049
        objects[CARD][FILESYSTEM]["MountPoints"] = [b"/media/card\0"]
        with claim_device(2050):
            count = len(calls)
            assert not adapter.eject(CARD)["removal"]["ready"]
            assert len(calls) == count
        passed.append("active-worker-refuses-entire-medium")
        objects[READER + "2"] = copy.deepcopy(objects[READER])
        objects[CARD + "3"] = copy.deepcopy(objects[CARD])
        objects[CARD + "3"][BLOCK].update(Drive=READER + "2", DeviceNumber=2051)
        for error in ("DeviceBusy", "NotAuthorized"):
            denied["Unmount"] = error
            assert not adapter.eject(CARD)["removal"]["ready"]
        denied.clear()
        assert adapter.eject(CARD)["removal"]["ready"]
        assert objects[CARD + "3"][FILESYSTEM]["MountPoints"]
        assert all(name in ("Mount", "Unmount") for _, name, _ in calls)
        assert all(options == {} for _, name, options in calls if name == "Unmount")
        passed.append("busy-denied-regular-unmount-and-other-slot")
        print(json.dumps({"passed": passed, "private_bus": True}))
    finally:
        loop.quit()
        thread.join(timeout=5)
        for registration in registrations:
            service.unregister_object(registration)
        service.close_sync(None)


def serve():
    """Serve the same snapshot to an external daemon on the private bus.

    Marker files let the parent hold a real GetManagedObjects reply and emit
    hotplug bursts without blocking the fixture's GLib main loop.
    """
    address = os.environ['DBUS_SESSION_BUS_ADDRESS']
    connection = Gio.DBusConnection.new_for_address_sync(
        address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    connection.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
                         'org.freedesktop.DBus', 'RequestName',
                         GLib.Variant('(su)', (BUS_NAME, 0)), None,
                         Gio.DBusCallFlags.NONE, 5000, None)
    objects = snapshot()
    types = {'Drive': 'o', 'Device': 'ay', 'DeviceNumber': 't', 'Size': 't',
             'TimeMediaDetected': 't', 'Removable': 'b', 'MountPoints': 'aay'}
    pending = []
    root = os.environ['FIXTURE_CONTROL']
    source = os.environ.get('FIXTURE_SOURCE')
    if source:
        objects[CARD][BLOCK]['DeviceNumber'] = os.stat(source).st_dev
        objects[CARD][FILESYSTEM]['MountPoints'] = [os.fsencode(source) + b'\0']
    notifications_enabled = ((source or os.environ.get('FIXTURE_NOTIFICATIONS') == '1')
                             and os.environ.get('FIXTURE_NO_NOTIFICATIONS') != '1')
    if notifications_enabled:
        connection.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
                             'org.freedesktop.DBus', 'RequestName',
                             GLib.Variant('(su)', ('org.freedesktop.Notifications', 0)), None,
                             Gio.DBusCallFlags.NONE, 5000, None)

    def reply(invocation):
        typed = {path: {iface: {key: GLib.Variant(types.get(key, 's'), value)
                               for key, value in props.items()}
                        for iface, props in interfaces.items()}
                 for path, interfaces in objects.items()}
        invocation.return_value(GLib.Variant('(a{oa{sa{sv}}})', (typed,)))

    def method(_conn, _sender, _path, _interface, name, _parameters, invocation):
        if name == 'GetManagedObjects':
            if os.path.exists(os.path.join(root, 'block')):
                pending.append(invocation)
                open(os.path.join(root, 'blocked'), 'w').close()
            else:
                reply(invocation)
        elif name == 'Unmount' and source:
            import sqlite3
            with sqlite3.connect(os.path.join(root, 'mdma', 'state.sqlite3')) as db:
                attempt = db.execute('SELECT lifecycle,pid,boot_id,start_ticks FROM worker_attempts').fetchone()
                intent = db.execute('SELECT status,identity FROM service_removals').fetchone()
            from mdma.service_workers import _identity_state
            worker_state = _identity_state(attempt[2], attempt[1], attempt[3])
            with open(os.path.join(root, 'unmounts'), 'a') as log:
                log.write(json.dumps([_path, _parameters.unpack(), attempt, intent, worker_state]) + '\n')
            if os.environ.get('FIXTURE_UNMOUNT_BUSY') == '1':
                invocation.return_dbus_error(BUS_NAME + '.Error.DeviceBusy', 'fixture busy')
            else:
                objects[_path][FILESYSTEM]['MountPoints'] = []
                invocation.return_value(GLib.Variant('()', ()))
        else:
            invocation.return_value(GLib.Variant('()', ()))

    info = Gio.DBusNodeInfo.new_for_xml(XML)
    registrations = [connection.register_object(ROOT, info.interfaces[0], method, None, None),
                     connection.register_object(CARD, info.interfaces[1], method, None, None)]
    if notifications_enabled:
        notifications = Gio.DBusNodeInfo.new_for_xml('''<node><interface name="org.freedesktop.Notifications">
          <method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/>
          <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
          <arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/>
          <arg type="u" direction="out"/></method></interface></node>''')
        def notify(_conn, _sender, _path, _interface, _name, parameters, invocation):
            args = parameters.unpack()
            with open(os.path.join(root, 'notifications'), 'a') as log:
                log.write(json.dumps([args[3], args[4]]) + '\n')
            invocation.return_value(GLib.Variant('(u)', (1,)))
        registrations.append(connection.register_object('/org/freedesktop/Notifications',
                                                        notifications.interfaces[0], notify, None, None))
    def control():
        if not os.path.exists(os.path.join(root, 'block')):
            while pending:
                reply(pending.pop(0))
        burst = os.path.join(root, 'burst')
        if os.path.exists(burst):
            os.unlink(burst)
            if os.path.exists(os.path.join(root, 'swap')):
                objects[READER][DRIVE]['TimeMediaDetected'] += 1
            for _ in range(5):
                connection.emit_signal(None, ROOT, 'org.freedesktop.DBus.ObjectManager',
                                       'InterfacesAdded', GLib.Variant('(oa{sa{sv}})', (CARD, {})))
        return True
    GLib.timeout_add(10, control)
    open(os.path.join(root, 'ready'), 'w').close()
    try:
        GLib.MainLoop().run()
    finally:
        for registration in registrations:
            connection.unregister_object(registration)
        connection.close_sync(None)


if __name__ == "__main__":
    serve() if os.environ.get('MDMA_UDISKS_SERVE') else run()
