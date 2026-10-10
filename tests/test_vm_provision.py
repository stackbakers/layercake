"""Failure and configuration contracts of reproducible VM provisioning."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import qemu, vm_provision  # noqa: E402


class VmProvisionCase(unittest.TestCase):
    def test_running_server_keeps_the_live_client_running(self):
        records = {
            role: qemu.GuestRecord(name=role, pid=number)
            for number, role in enumerate(vm_provision.NAMES, 100)
        }
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(vm_provision, "image", return_value=Path(directory) / "base"),
            patch.object(qemu, "load_manifest", side_effect=lambda name, root: records[name]),
            patch.object(qemu, "_pid_alive", return_value=True),
            patch.object(
                qemu, "reattach", side_effect=lambda name, **kw: qemu.GuestHandle(records[name], [])
            ),
            patch.object(qemu, "abrupt_stop") as stopping,
            patch.object(qemu, "relaunch") as restarting,
            patch.object(
                vm_provision, "wait_ready", side_effect=vm_provision.ProvisionError("ready")
            ),
        ):
            with self.assertRaisesRegex(vm_provision.ProvisionError, "ready"):
                vm_provision.provision(Path(directory))
        stopping.assert_not_called()
        restarting.assert_not_called()

    def test_server_restart_restarts_live_client_on_the_same_disks(self):
        from dataclasses import replace

        records = {
            role: qemu.GuestRecord(name=role, pid=number, argv=["qemu"], disks=[role + ".qcow2"])
            for number, role in enumerate(vm_provision.NAMES, 100)
        }
        alive = {100: False, 101: True, 102: True}

        def attach(name, **kwargs):
            return qemu.GuestHandle(records[name], [])

        def stop(pid, *, guest):
            self.assertIs(guest, records["nfs-client"])
            alive[pid] = False
            return {"exit_observed": True}

        def restart(name, **kwargs):
            fresh = replace(records[name], pid=records[name].pid + 10)
            alive[fresh.pid] = True
            return qemu.GuestHandle(fresh, [])

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(vm_provision, "image", return_value=Path(directory) / "base"),
            patch.object(qemu, "load_manifest", side_effect=lambda name, root: records[name]),
            patch.object(qemu, "_pid_alive", side_effect=lambda pid: alive[pid]),
            patch.object(qemu, "reattach", side_effect=attach),
            patch.object(qemu, "abrupt_stop", side_effect=stop) as stopping,
            patch.object(qemu, "relaunch", side_effect=restart) as restarting,
            patch.object(
                vm_provision, "wait_ready", side_effect=vm_provision.ProvisionError("ready")
            ),
        ):
            with self.assertRaisesRegex(vm_provision.ProvisionError, "ready"):
                vm_provision.provision(Path(directory))
        self.assertEqual(stopping.call_count, 1)
        self.assertEqual(
            [call.args[0] for call in restarting.call_args_list], ["nfs-server", "nfs-client"]
        )
        self.assertEqual(records["nfs-client"].disks, ["nfs-client.qcow2"])

    def test_interrupted_reconnection_is_completed_on_retry(self):
        for failure in ("before_stop", "after_stop"):
            with self.subTest(failure=failure):
                self._assert_interrupted_reconnection(failure)

    def _assert_interrupted_reconnection(self, failure):
        from dataclasses import replace

        with tempfile.TemporaryDirectory() as directory:
            records = {
                role: qemu.GuestRecord(
                    name=role, pid=number, argv=["qemu"], disks=[role + ".qcow2"]
                )
                for number, role in enumerate(vm_provision.NAMES, 100)
            }
            alive = {100: False, 101: True, 102: True}
            interrupted = False

            def attach(name, **kwargs):
                nonlocal interrupted
                if name == "nfs-client" and failure == "before_stop" and not interrupted:
                    interrupted = True
                    raise qemu.DiskBusy("client disk temporarily locked")
                return qemu.GuestHandle(records[name], [])

            def stop(pid, *, guest):
                alive[pid] = False
                return {"exit_observed": True}

            def restart(name, **kwargs):
                nonlocal interrupted
                if name == "nfs-client" and failure == "after_stop" and not interrupted:
                    interrupted = True
                    raise qemu.VmError("client launch interrupted")
                records[name] = replace(records[name], pid=records[name].pid + 10)
                alive[records[name].pid] = True
                return qemu.GuestHandle(records[name], [])

            with (
                patch.object(vm_provision, "image", return_value=Path(directory) / "base"),
                patch.object(qemu, "load_manifest", side_effect=lambda name, root: records[name]),
                patch.object(qemu, "_pid_alive", side_effect=lambda pid: alive[pid]),
                patch.object(qemu, "reattach", side_effect=attach),
                patch.object(qemu, "abrupt_stop", side_effect=stop) as stopping,
                patch.object(qemu, "relaunch", side_effect=restart) as restarting,
                patch.object(
                    vm_provision, "wait_ready", side_effect=vm_provision.ProvisionError("ready")
                ),
            ):
                with self.assertRaises(qemu.VmError):
                    vm_provision.provision(Path(directory))
                self.assertTrue(alive[records["nfs-server"].pid])
                with self.assertRaisesRegex(vm_provision.ProvisionError, "ready"):
                    vm_provision.provision(Path(directory))
                self.assertTrue(alive[records["nfs-client"].pid])
                self.assertEqual(records["nfs-client"].disks, ["nfs-client.qcow2"])
                self.assertEqual(stopping.call_count, 1)
                self.assertEqual(
                    [call.args[0] for call in restarting.call_args_list].count("nfs-server"), 1
                )
                self.assertEqual(restarting.call_args.args[0], "nfs-client")
                stopping.reset_mock()
                restarting.reset_mock()
                # Once reconnected, another run must reuse the running pair.
                with self.assertRaisesRegex(vm_provision.ProvisionError, "ready"):
                    vm_provision.provision(Path(directory))
                stopping.assert_not_called()
                restarting.assert_not_called()

    def test_failed_guest_command_is_reported_instead_of_ready(self):
        failure = subprocess.CompletedProcess([], 1, "", "guest provisioning failed")
        with patch.object(vm_provision.subprocess, "run", return_value=failure):
            with self.assertRaisesRegex(vm_provision.ProvisionError, "guest provisioning failed"):
                vm_provision.ssh(Path("/fixture"), "powerloss", "false")
            result = vm_provision.ssh(Path("/fixture"), "powerloss", "false", check=False)
            self.assertEqual(result.returncode, 1)

    def test_cached_image_with_wrong_hash_is_never_used(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "images").mkdir()
            path = root / "images" / vm_provision.IMAGE_NAME
            path.write_bytes(b"wrong image")
            with self.assertRaisesRegex(vm_provision.ProvisionError, "SHA512 mismatch"):
                vm_provision.image(root)
            self.assertEqual(path.read_bytes(), b"wrong image")

    def test_valid_cached_image_needs_no_download(self):
        content = b"pinned test image"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "images").mkdir()
            path = root / "images" / vm_provision.IMAGE_NAME
            path.write_bytes(content)
            with patch.object(vm_provision, "IMAGE_SHA512", hashlib.sha512(content).hexdigest()):
                self.assertEqual(vm_provision.image(root), path)

    def test_existing_unowned_disk_is_preserved_and_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            role = root / "nfs-server"
            role.mkdir()
            disk = role / "os.qcow2"
            disk.write_bytes(b"unrelated disk")
            with self.assertRaisesRegex(vm_provision.ProvisionError, "unowned disk"):
                vm_provision.prepare_guest(root, "nfs-server", root / "base")
            self.assertEqual(disk.read_bytes(), b"unrelated disk")

    def test_guest_network_separates_management_and_nfs(self):
        server = vm_provision.network_config("nfs-server")["ethernets"]
        client = vm_provision.network_config("nfs-client")["ethernets"]
        self.assertTrue(server["mgmt0"]["dhcp4"])
        self.assertEqual(server["private0"]["addresses"], [vm_provision.SERVER_IP + "/24"])
        self.assertEqual(client["private0"]["addresses"], [vm_provision.CLIENT_IP + "/24"])
        self.assertNotEqual(server["private0"]["match"], client["private0"]["match"])
        self.assertNotIn("private0", vm_provision.network_config("powerloss")["ethernets"])

    def test_non_root_guest_identity_and_separate_persistent_disks(self):
        config = vm_provision.cloud_config("powerloss", "public", "private", "host public")
        self.assertEqual(config["users"][0]["uid"], 4242)
        self.assertEqual(config["users"][0]["name"], "mdmatest")
        self.assertFalse(config["ssh_pwauth"])
        commands = json.dumps(config["runcmd"])
        self.assertIn("/dev/vdb", commands)
        self.assertIn("/dev/vdc", commands)
        self.assertIn("/home/mdmatest/.local/state", commands)
        self.assertIn("/srv/mdma-target", commands)


if __name__ == "__main__":
    unittest.main()
