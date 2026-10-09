"""Unit tests for VM lifecycle tooling: QMP, locks, manifests, scenarios."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
from unittest.mock import patch

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(WORKSPACE, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import (  # noqa: E402
    checks,
    nfs_scenarios,
    powerloss,
    qemu,
    vmenv,
)

from tests.helpers import BaseCase, write  # noqa: E402


class DiskLockCase(BaseCase):
    def test_second_writer_is_refused(self) -> None:
        disk = self.path("disk.qcow2")
        write(disk.encode(), b"")
        with qemu.DiskLock(disk):
            with self.assertRaises(qemu.DiskBusy):
                with qemu.DiskLock(disk):
                    pass

    def test_release_allows_the_next_writer(self) -> None:
        disk = self.path("disk.qcow2")
        write(disk.encode(), b"")
        with qemu.DiskLock(disk):
            pass
        with qemu.DiskLock(disk):
            pass


class ManifestCase(BaseCase):
    def _guest(self, name="vm-a", **overrides):
        record = qemu.GuestRecord(
            name=name,
            pid=None,
            qmp_socket=self.path(f"{name}.qmp"),
            disks=[self.path(f"{name}.qcow2")],
            management_forward=("127.0.0.1", 2222),
        )
        for key, value in overrides.items():
            setattr(record, key, value)
        return record

    def test_manifest_round_trip_outside_the_writable_layer(self) -> None:
        state_root = self.path("state")
        guest = self._guest()
        path = qemu.write_manifest(guest, state_root)
        self.assertTrue(os.path.isfile(path))
        loaded = qemu.load_manifest("vm-a", state_root)
        self.assertEqual(loaded.disks, guest.disks)
        self.assertEqual(loaded.management_forward, ("127.0.0.1", 2222))

    def test_duplicate_startup_is_refused_while_the_guest_is_live(self) -> None:
        state_root = self.path("state")
        guest = self._guest(pid=12345)
        qemu.write_manifest(guest, state_root)
        with patch.object(qemu, "_pid_alive", return_value=True), patch.object(
            qemu, "_process_is_ours", return_value=True
        ):
            with self.assertRaises(qemu.DiskBusy):
                qemu.launch(
                    self._guest(),
                    state_root=state_root,
                    qemu_argv=["true"],
                )

    def test_reconciliation_classifies_live_stale_and_unknown(self) -> None:
        state_root = self.path("state")
        qemu.write_manifest(self._guest("live", pid=101), state_root)
        qemu.write_manifest(self._guest("stale", pid=102), state_root)
        qemu.write_manifest(self._guest("unknown", pid=103), state_root)
        alive = {101: (True, True), 102: (False, False), 103: (True, False)}

        def fake_alive(pid):
            return alive[pid][0]

        def fake_ours(pid):
            return alive[pid][1]

        with patch.object(qemu, "_pid_alive", fake_alive), patch.object(
            qemu, "_process_is_ours", fake_ours
        ):
            report = qemu.reconcile(state_root)
        self.assertEqual(report["live"], ["live"])
        self.assertEqual(report["stale"], ["stale"])
        self.assertEqual(report["unknown"], ["unknown"])

    def test_unknown_ownership_prevents_destructive_cleanup(self) -> None:
        # The contract: unknown entries are reported, never removed.
        state_root = self.path("state")
        qemu.write_manifest(self._guest("mystery", pid=104), state_root)
        with patch.object(qemu, "_pid_alive", return_value=True), patch.object(
            qemu, "_process_is_ours", return_value=False
        ):
            report = qemu.reconcile(state_root)
        self.assertIn("mystery", report["unknown"])
        self.assertTrue(os.path.isfile(qemu.state_path("mystery", state_root)))


class AbruptStopCase(BaseCase):
    def test_abrupt_stop_observes_the_exit_of_a_real_process(self) -> None:
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            result = qemu.abrupt_stop(child.pid, timeout=10)
        finally:
            child.wait(timeout=10)
        self.assertTrue(result["stopped"])
        self.assertTrue(result["exit_observed"])

    def test_abrupt_stop_on_a_dead_process_reports_the_fact(self) -> None:
        result = qemu.abrupt_stop(None)
        self.assertFalse(result["stopped"])
        self.assertFalse(result["exit_observed"])


class QmpStubCase(BaseCase):
    def _stub_qmp_server(self) -> tuple[str, threading.Thread]:
        path = self.path("test.qmp")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
        server.listen(1)

        def serve() -> None:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                conn_file = conn.makefile("rb")
                try:
                    conn.sendall(b'{"QMP": {"version": {"qemu": {"micro": 0}}}}\n')
                    request = conn_file.readline()
                    payload = json.loads(request)
                    assert payload["execute"] == "qmp_capabilities"
                    conn.sendall(b'{"return": {}}\n')
                    request = conn_file.readline()
                    payload = json.loads(request)
                    assert payload["execute"] == "query-status"
                    conn.sendall(
                        b'{"return": {"status": "running", "singlestep": false}}\n'
                    )
                    conn_file.readline()  # any trailing request
                    conn.sendall(b'{"return": {}}\n')
                except (OSError, ValueError):
                    pass  # the test ended before the exchange completed
                finally:
                    try:
                        conn_file.close()
                    except OSError:
                        pass

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        return path, thread

    def test_qmp_handshake_and_status(self) -> None:
        path, _thread = self._stub_qmp_server()
        with qemu.QmpClient(path) as client:
            status = client.query_status()
        self.assertEqual(status["return"]["status"], "running")


class QemuArgvCase(BaseCase):
    def _guest(self) -> qemu.GuestRecord:
        return qemu.GuestRecord(
            name="vm",
            qmp_socket=self.path("vm.qmp"),
            disks=[self.path("disk.qcow2")],
            management_forward=("127.0.0.1", 2223),
            private_endpoint="listen:127.0.0.1:4444",
        )

    def test_missing_kvm_fails_without_emulation_fallback(self) -> None:
        with patch.object(
            checks,
            "kvm_device_check",
            return_value=checks.CheckResult("kvm", "missing", "no device", action="provide kvm"),
        ):
            with self.assertRaises(qemu.VmError) as ctx:
                qemu.build_qemu_argv(self._guest())
        message = str(ctx.exception).lower()
        self.assertIn("kvm", message)
        self.assertNotIn("tcg", message)

    def test_argv_pins_kvm_and_records_settings(self) -> None:
        ok = checks.CheckResult("kvm", "ok", "/dev/kvm", version="12")
        with patch.object(checks, "kvm_device_check", return_value=ok), patch.object(
            qemu.shutil, "which", return_value="/usr/bin/qemu-system-x86_64"
        ):
            argv = qemu.build_qemu_argv(self._guest())
        joined = " ".join(argv)
        self.assertIn("accel=kvm", joined)
        self.assertNotIn("tcg", joined)
        self.assertIn("cache=none", joined)
        self.assertIn("hostfwd=tcp:127.0.0.1:2223-:22", joined)
        self.assertIn("socket,id=private,listen=127.0.0.1:4444", joined)


class VmEnvironmentCase(BaseCase):
    def _manifest(self, path: str, **overrides) -> str:
        server = vmenv.Guest(
            role="server",
            host="192.168.121.10",
            port=22,
            user="root",
            key="k",
            archive="/srv/archive",
        )
        client = vmenv.Guest(
            role="client",
            host="192.168.121.11",
            port=22,
            user="root",
            key="k",
            mount="/mnt/archive",
        )
        for key, value in overrides.pop("server", {}).items():
            object.__setattr__(server, key, value)
        for key, value in overrides.pop("client", {}).items():
            object.__setattr__(client, key, value)
        return vmenv.write_environment_manifest(
            path, server=server, client=client, **overrides
        )

    def test_manifest_round_trip_and_identity_validation(self) -> None:
        path = self._manifest(self.path("env.json"))
        environment = vmenv.load_environment(path)
        self.assertTrue(environment.as_dict()["controller_mode"], "host")
        vmenv.validate_identity(environment)

    def test_undeclared_machines_are_refused(self) -> None:
        path = self.path("env.json")
        server = vmenv.Guest(role="server", host="h", port=22, user="u", key="k")
        client = vmenv.Guest(role="client", host="h", port=22, user="u", key="k")
        vmenv.write_environment_manifest(
            path, server=server, client=client, designated_disposable=False
        )
        with self.assertRaises(vmenv.VmEnvironmentError) as ctx:
            vmenv.load_environment(path)
        self.assertIn("disposable", str(ctx.exception))

    def test_identity_mismatch_is_rejected(self) -> None:
        path = self._manifest(
            self.path("env.json"),
            client={"uid": 5000},
        )
        with self.assertRaises(vmenv.VmEnvironmentError) as ctx:
            vmenv.load_environment(path)
        self.assertIn("uid", str(ctx.exception))

    def test_root_test_user_is_rejected(self) -> None:
        path = self._manifest(
            self.path("env.json"),
            client={"test_user": "root"},
            server={"test_user": "root"},
        )
        with self.assertRaises(vmenv.VmEnvironmentError) as ctx:
            vmenv.load_environment(path)
        self.assertIn("root", str(ctx.exception))


class NfsScenarioHelperCase(BaseCase):
    def test_findmnt_parsing_and_identity_verification(self) -> None:
        row = "server:/srv/archive nfs4 rw,relatime,vers=4.2,hard\n"
        identity = nfs_scenarios.parse_findmnt(row)
        self.assertEqual(identity["fstype"], "nfs4")
        result = nfs_scenarios.verify_mount_identity(identity, mount="/mnt/archive")
        self.assertEqual(result["status"], "passed")

    def test_soft_mount_fails_identity_verification(self) -> None:
        identity = {"source": "s:/a", "fstype": "nfs4", "options": ["rw", "soft"]}
        result = nfs_scenarios.verify_mount_identity(identity, mount="/mnt/archive")
        self.assertEqual(result["status"], "failed")

    def test_synthetic_fstype_is_never_accepted(self) -> None:
        identity = {"source": "/tmp/fake", "fstype": "ext4", "options": ["rw", "hard"]}
        result = nfs_scenarios.verify_mount_identity(identity, mount="/mnt/archive")
        self.assertEqual(result["status"], "failed")


class PowerlossHelperCase(BaseCase):
    def test_layout_rejects_ephemeral_storage(self) -> None:
        paths = powerloss.layout("/tmp", "ephemeral")
        with self.assertRaises(powerloss.PowerlossEnvironmentError) as ctx:
            powerloss.validate_layout(paths)
        self.assertIn("ephemeral", str(ctx.exception))

    def test_wait_for_boundary_and_markers(self) -> None:
        marker_dir = self.path("markers")
        os.makedirs(marker_dir)
        clock = {"now": 0.0}

        def fake_clock() -> float:
            return clock["now"]

        def write_later() -> None:
            clock["now"] += 5.0
            write(powerloss.marker_path(marker_dir, "publication").encode(), b"{}")

        import threading

        thread = threading.Thread(target=write_later)
        thread.start()
        observed = powerloss.wait_for_boundary(
            marker_dir, "publication", timeout=100.0, poll=0.0, clock=fake_clock
        )
        thread.join()
        self.assertTrue(observed)
        self.assertIsNotNone(powerloss.read_boundary_marker(marker_dir, "publication"))
        self.assertIsNone(powerloss.read_boundary_marker(marker_dir, "local-commit"))

    def test_snapshot_hashes_existing_files_without_touching_them(self) -> None:
        write(self.path("dest/a.bin").encode(), b"one")
        write(self.path("dest/b.bin").encode(), b"two")
        before = powerloss.snapshot_existing_files(self.path("dest"))
        after = powerloss.snapshot_existing_files(self.path("dest"))
        self.assertEqual(before, after)
        self.assertEqual(len(before), 2)

    def test_boundaries_are_declared(self) -> None:
        self.assertEqual(
            powerloss.BOUNDARIES, ("publication", "target-receipt", "local-commit")
        )


if __name__ == "__main__":
    import unittest

    unittest.main()
