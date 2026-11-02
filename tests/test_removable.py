"""Deterministic UDisks object snapshots, without desktop dependencies."""

from __future__ import annotations

import os
import subprocess
import sys

from mdma.removable import BLOCK, DRIVE, FILESYSTEM, UDisks
from tests.helpers import BaseCase

READER = "/org/freedesktop/UDisks2/drives/reader"
CARD = "/org/freedesktop/UDisks2/block_devices/sdb1"


def snapshot():
    return {
        READER: {
            DRIVE: {
                "ConnectionBus": "usb",
                "Removable": False,
                "Serial": "reader",
                "TimeMediaDetected": 100,
            }
        },
        CARD: {
            BLOCK: {
                "Drive": READER,
                "Device": b"/dev/sdb1\0",
                "DeviceNumber": 2049,
                "IdUUID": "copied",
                "Size": 1024,
            },
            FILESYSTEM: {"MountPoints": [b"/media/card\0"]},
        },
    }


class FakeTransport:
    def __init__(self):
        self.objects = snapshot()
        self.calls = []

    def snapshot(self):
        return self.objects


class DiscoveryCase(BaseCase):
    def test_usb_nonremovable_and_separate_identities(self):
        transport = FakeTransport()
        first = UDisks(transport).devices()[0]
        self.assertEqual(first.reader_serial, "reader")
        self.assertEqual(first.uuid, "copied")
        self.assertEqual(first.mount_points, ("/media/card",))
        transport.objects[READER][DRIVE]["TimeMediaDetected"] = 200
        second = UDisks(transport).devices()[0]
        self.assertNotEqual(first.media_generation, second.media_generation)

    def test_importing_cli_does_not_load_gi(self):
        result = subprocess.run(
            [sys.executable, "-c", "import mdma.cli,sys; assert 'gi' not in sys.modules"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_devices_and_device_scan(self):
        import json
        from unittest.mock import patch

        adapter = UDisks(FakeTransport())
        source = self.make_source({"unknown.txt": b"data"})
        adapter.transport.objects[CARD][FILESYSTEM]["MountPoints"] = [os.fsencode(source)]
        adapter.transport.objects[CARD][BLOCK]["DeviceNumber"] = os.stat(source).st_dev
        config = self.write_config(self.local_profile(self.path("target")))
        with patch("mdma.cli.UDisks", return_value=adapter):
            code, output, error = self.run_cli("devices", "--json")
            self.assertEqual(code, 0, error)
            self.assertEqual(json.loads(output)["devices"][0]["object_path"], CARD)
            code, output, error = self.run_cli(
                "scan", "--device", CARD, "--profile", "test", "--config", config, "--json"
            )
            self.assertEqual(code, 4, error)
            self.assertIn("unknown.txt", output)

    def test_duplicate_uuid_does_not_select_another_medium(self):
        from copy import deepcopy

        transport = FakeTransport()
        other_reader = READER + "2"
        other_card = CARD + "2"
        transport.objects[other_reader] = deepcopy(transport.objects[READER])
        transport.objects[other_card] = deepcopy(transport.objects[CARD])
        transport.objects[other_card][BLOCK]["Drive"] = other_reader
        adapter = UDisks(transport)
        self.assertEqual(len(adapter.devices()), 2)
        self.assertEqual(adapter.select(other_card).reader, other_reader)
        with self.assertRaises(OSError):
            adapter.select("copied")

    def test_multiple_filesystems_require_explicit_selection(self):
        from copy import deepcopy

        transport = FakeTransport()
        transport.objects[CARD + "2"] = deepcopy(transport.objects[CARD])
        adapter = UDisks(transport)
        with self.assertRaisesRegex(OSError, "multiple filesystems"):
            adapter.select(READER)
        self.assertEqual(adapter.select(CARD).object_path, CARD)
        self.assertEqual(adapter.select(CARD + "2").object_path, CARD + "2")

    def test_source_and_device_are_mutually_exclusive(self):
        code, _, _ = self.run_cli("scan", "/tmp", "--device", CARD, "--profile", "test")
        self.assertEqual(code, 2)

    def test_existing_mount_is_preserved(self):
        from unittest.mock import Mock

        transport = FakeTransport()
        transport.mount = Mock()
        device, path, created = UDisks(transport).source(CARD)
        self.assertEqual(path, "/media/card")
        self.assertFalse(created)
        transport.mount.assert_not_called()

    def test_readonly_mount_and_denial_without_retry(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        transport = FakeTransport()
        transport.objects[CARD][FILESYSTEM]["MountPoints"] = []

        def mount(path):
            transport.objects[path][FILESYSTEM]["MountPoints"] = [b"/media/card\0"]
            return "/media/card"

        transport.mount = Mock(side_effect=mount)
        with patch("mdma.removable.os.statvfs", return_value=SimpleNamespace(f_flag=os.ST_RDONLY)):
            _, path, created = UDisks(transport).source(CARD)
        self.assertTrue(created)
        self.assertEqual(path, "/media/card")
        transport.objects[CARD][FILESYSTEM]["MountPoints"] = []
        transport.mount = Mock(side_effect=OSError("NotAuthorized"))
        with self.assertRaisesRegex(OSError, "NotAuthorized"):
            UDisks(transport).source(CARD)
        transport.mount.assert_called_once_with(CARD)

    def test_writable_mount_response_is_not_accepted(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        transport = FakeTransport()
        transport.objects[CARD][FILESYSTEM]["MountPoints"] = []

        def mount(path):
            transport.objects[path][FILESYSTEM]["MountPoints"] = [b"/media/card\0"]
            return "/media/card"

        transport.mount = Mock(side_effect=mount)
        with patch("mdma.removable.os.statvfs", return_value=SimpleNamespace(f_flag=0)):
            with self.assertRaisesRegex(OSError, "read-only mount"):
                UDisks(transport).source(CARD)
        transport.mount.assert_called_once()

    def test_regular_eject_covers_all_partitions(self):
        from copy import deepcopy
        from unittest.mock import Mock

        transport = FakeTransport()
        transport.objects[CARD + "2"] = deepcopy(transport.objects[CARD])
        transport.objects[CARD + "2"][BLOCK]["DeviceNumber"] = 2050
        transport.unmount = Mock(
            side_effect=lambda path: transport.objects[path][FILESYSTEM].update(MountPoints=[])
        )
        result = UDisks(transport).eject(CARD)
        self.assertTrue(result["removal"]["ready"])
        self.assertEqual(len(result["filesystems"]), 2)
        self.assertEqual(transport.unmount.call_count, 2)
        self.assertEqual(transport.unmount.call_args_list[0].args, (CARD,))

    def test_busy_and_denied_eject_preserve_failed_status(self):
        from copy import deepcopy
        from unittest.mock import Mock

        for error in ("DeviceBusy", "NotAuthorized"):
            with self.subTest(error=error):
                transport = FakeTransport()
                transport.objects[CARD + "2"] = deepcopy(transport.objects[CARD])
                transport.objects[CARD + "2"][BLOCK]["DeviceNumber"] = 2050

                def unmount(path, error=error, transport=transport):
                    if path == CARD:
                        raise OSError(error)
                    transport.objects[path][FILESYSTEM]["MountPoints"] = []

                transport.unmount = Mock(side_effect=unmount)
                result = UDisks(transport).eject(READER)
                self.assertFalse(result["removal"]["ready"])
                self.assertEqual(result["filesystems"][0]["status"], "failed")
                self.assertEqual(result["filesystems"][1]["status"], "unmounted")

    def test_eject_refuses_active_worker_before_any_unmount(self):
        from unittest.mock import Mock

        from mdma.source_claim import claim_device

        transport = FakeTransport()
        transport.unmount = Mock()
        with claim_device(2049):
            result = UDisks(transport).eject(CARD)
        self.assertFalse(result["removal"]["ready"])
        transport.unmount.assert_not_called()

    def test_eject_expected_identity_rejects_replacement_before_unmount(self):
        from dataclasses import asdict
        from unittest.mock import Mock
        from mdma.service_workers import _source_identity

        transport = FakeTransport()
        adapter = UDisks(transport)
        identity = _source_identity(asdict(adapter.select(CARD)))
        transport.objects[READER][DRIVE]["TimeMediaDetected"] += 1
        transport.unmount = Mock()
        result = adapter.eject(CARD, expected_identity=identity)
        self.assertFalse(result["removal"]["ready"])
        transport.unmount.assert_not_called()

    def test_eject_expected_identity_allows_matching_medium(self):
        from dataclasses import asdict
        from unittest.mock import Mock
        from mdma.service_workers import _source_identity

        transport = FakeTransport()
        adapter = UDisks(transport)
        identity = _source_identity(asdict(adapter.select(CARD)))
        transport.unmount = Mock(side_effect=lambda path:
            transport.objects[path][FILESYSTEM].update(MountPoints=[]))
        self.assertTrue(adapter.eject(CARD, expected_identity=identity)["removal"]["ready"])
        transport.unmount.assert_called_once_with(CARD)

    def test_eject_does_not_touch_other_slot(self):
        from copy import deepcopy
        from unittest.mock import Mock

        transport = FakeTransport()
        transport.objects[READER + "2"] = deepcopy(transport.objects[READER])
        transport.objects[CARD + "2"] = deepcopy(transport.objects[CARD])
        transport.objects[CARD + "2"][BLOCK]["Drive"] = READER + "2"
        transport.unmount = Mock(
            side_effect=lambda path: transport.objects[path][FILESYSTEM].update(MountPoints=[])
        )
        result = UDisks(transport).eject(CARD)
        self.assertTrue(result["removal"]["ready"])
        transport.unmount.assert_called_once_with(CARD)
        self.assertTrue(transport.objects[CARD + "2"][FILESYSTEM]["MountPoints"])

    def test_unmounted_does_not_claim_backup_or_unknown_file_coverage(self):
        import json
        from unittest.mock import Mock, patch

        transport = FakeTransport()
        transport.unmount = Mock(
            side_effect=lambda path: transport.objects[path][FILESYSTEM].update(MountPoints=[])
        )
        with patch("mdma.cli.UDisks", return_value=UDisks(transport)):
            code, output, error = self.run_cli("eject", CARD, "--json")
        self.assertEqual(code, 0, error)
        report = json.loads(output)
        self.assertTrue(report["removal"]["ready"])
        self.assertIsNone(report["backup_coverage"]["whole_card_covered"])
        self.assertEqual(report["backup_coverage"]["unknown_files"], "not_checked")

    def test_forked_worker_checks_mount_without_inherited_bus(self):
        from unittest.mock import Mock

        transport = FakeTransport()
        source = self.make_source({"photo.jpg": b"photo"})
        transport.objects[CARD][FILESYSTEM]["MountPoints"] = [os.fsencode(source)]
        transport.objects[CARD][BLOCK]["DeviceNumber"] = os.stat(source).st_dev
        adapter = UDisks(transport)
        observation = adapter.observation(adapter.select(CARD), source, False)
        guard = adapter.guard(observation)
        guard()
        pid = os.fork()
        if pid == 0:
            transport.snapshot = Mock(side_effect=AssertionError("inherited bus used"))
            try:
                guard()
            except BaseException:
                os._exit(1)
            os._exit(0)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0)

    def test_automounter_race_reuses_only_same_medium(self):
        from unittest.mock import Mock

        from mdma.removable import BUS_NAME, DeviceError

        for changed in (False, True):
            with self.subTest(changed=changed):
                transport = FakeTransport()
                transport.objects[CARD][FILESYSTEM]["MountPoints"] = []

                def mount(path, transport=transport, changed=changed):
                    transport.objects[path][FILESYSTEM]["MountPoints"] = [b"/media/card\0"]
                    if changed:
                        transport.objects[READER][DRIVE]["TimeMediaDetected"] += 1
                    raise DeviceError(
                        "already mounted", remote_name=BUS_NAME + ".Error.AlreadyMounted"
                    )

                transport.mount = Mock(side_effect=mount)
                if changed:
                    with self.assertRaisesRegex(DeviceError, "medium changed"):
                        UDisks(transport).source(CARD)
                else:
                    _, path, created = UDisks(transport).source(CARD)
                    self.assertEqual(path, "/media/card")
                    self.assertFalse(created)
                transport.mount.assert_called_once_with(CARD)

    def test_mount_denial_is_not_hidden_by_concurrent_mount(self):
        from mdma.removable import BUS_NAME, DeviceError
        transport = FakeTransport()
        transport.objects[CARD][FILESYSTEM]["MountPoints"] = []

        def mount(path):
            transport.objects[path][FILESYSTEM]["MountPoints"] = [b"/media/card\0"]
            raise DeviceError("denied", remote_name=BUS_NAME + ".Error.NotAuthorized")

        transport.mount = mount
        with self.assertRaisesRegex(DeviceError, "denied"):
            UDisks(transport).source(CARD)
