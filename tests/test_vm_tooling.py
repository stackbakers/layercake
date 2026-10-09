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


class LaunchLockCase(BaseCase):
    """Disk locks must outlive the start and cover the guest lifetime."""

    def _guest(self, name: str = "lock-vm") -> qemu.GuestRecord:
        disk = self.path(f"{name}.qcow2")
        write(disk.encode(), b"")
        return qemu.GuestRecord(
            name=name,
            qmp_socket=self.path(f"{name}.qmp"),
            disks=[disk],
        )

    @staticmethod
    def _running_qmp_stub():
        class _StubClient:
            def __init__(self, path: str, timeout: float = 10.0):
                pass

            def __enter__(self) -> _StubClient:
                return self

            def __exit__(self, *exc_info: object) -> bool:
                return False

            def query_status(self) -> dict:
                return {"return": {"status": "running"}}

        return _StubClient

    def test_locks_persist_after_a_successful_start_until_proven_exit(self) -> None:
        guest = self._guest()
        state_root = self.path("state")
        with patch.object(qemu, "QmpClient", self._running_qmp_stub()):
            handle = qemu.launch(
                guest,
                state_root=state_root,
                qemu_argv=[sys.executable, "-c", "import time; time.sleep(30)"],
                timeout=15,
            )
        try:
            # The handle keeps the lock: a second writer is refused while
            # the guest lives.
            with self.assertRaises(qemu.DiskBusy):
                with qemu.DiskLock(guest.disks[0]):
                    pass
            stop = qemu.stop_guest(handle, state_root=state_root)
        finally:
            # Never leak the sleeping "qemu" child.
            qemu.abrupt_stop(handle.pid)
        self.assertTrue(stop["exit_observed"])
        # Only after the proven exit may the next writer acquire the disk.
        with qemu.DiskLock(guest.disks[0]):
            pass
        self.assertFalse(os.path.exists(qemu.state_path("lock-vm", state_root)))

    def test_duplicate_launch_is_refused_while_the_handle_holds_the_disk(self) -> None:
        guest = self._guest("dup-vm")
        state_root = self.path("state")
        with patch.object(qemu, "QmpClient", self._running_qmp_stub()):
            handle = qemu.launch(
                guest,
                state_root=state_root,
                qemu_argv=[sys.executable, "-c", "import time; time.sleep(30)"],
                timeout=15,
            )
        try:
            with self.assertRaises(qemu.DiskBusy):
                qemu.launch(
                    guest,
                    state_root=state_root,
                    qemu_argv=[sys.executable, "-c", "import time; time.sleep(30)"],
                    timeout=15,
                )
        finally:
            qemu.stop_guest(handle, state_root=state_root)

    def test_reattach_reestablishes_locks_after_a_controller_restart(self) -> None:
        guest = self._guest("reattach-vm")
        state_root = self.path("state")
        with patch.object(qemu, "QmpClient", self._running_qmp_stub()):
            handle = qemu.launch(
                guest,
                state_root=state_root,
                qemu_argv=[sys.executable, "-c", "import time; time.sleep(30)"],
                timeout=15,
            )
        # Simulate a controller restart: the old locks die with the old
        # process, the persistent manifest still names the live guest.
        handle.release_locks()
        with patch.object(qemu, "_pid_alive", return_value=True), patch.object(
            qemu, "_process_is_ours", return_value=True
        ):
            reacquired = qemu.reattach("reattach-vm", state_root=state_root)
        try:
            with self.assertRaises(qemu.DiskBusy):
                with qemu.DiskLock(guest.disks[0]):
                    pass
        finally:
            qemu.stop_guest(reacquired, state_root=state_root)

    def test_reattach_refuses_a_guest_that_is_no_longer_live(self) -> None:
        guest = self._guest("stale-vm")
        state_root = self.path("state")
        qemu.write_manifest(guest, state_root)
        with patch.object(qemu, "_pid_alive", return_value=False):
            with self.assertRaises(qemu.VmError):
                qemu.reattach("stale-vm", state_root=state_root)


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
            "kvm_vm_creation_check",
            return_value=checks.CheckResult(
                "kvm_vm", "unusable", "no device", action="provide kvm"
            ),
        ):
            with self.assertRaises(qemu.VmError) as ctx:
                qemu.build_qemu_argv(self._guest())
        message = str(ctx.exception).lower()
        self.assertIn("kvm", message)
        self.assertNotIn("tcg", message)

    def test_argv_pins_kvm_and_records_settings(self) -> None:
        ok = checks.CheckResult("kvm_vm", "ok", "KVM VM creation works")
        with patch.object(checks, "kvm_vm_creation_check", return_value=ok), patch.object(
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


class PowerlossProcedureCase(BaseCase):
    """The procedure observes real markers and verifies recovery."""

    def _fake_ssh(self, marker_seen: bool = True, verify_rc: int = 0):
        def ssh(command: str, timeout: float = 120.0) -> subprocess.CompletedProcess:
            if command.startswith("test -f "):
                return subprocess.CompletedProcess([], 0 if marker_seen else 1, "", "")
            if "sha256sum" in command:
                return subprocess.CompletedProcess(
                    [], 0, "abcd1234  ./DCIM/DSC0001.ARW\n", ""
                )
            if "grep -o" in command:
                return subprocess.CompletedProcess(
                    [], 0, '"job_id": "job-1"', ""
                )
            if command.startswith("~/venv/bin/mdma verify"):
                return subprocess.CompletedProcess([], verify_rc, "{}", "")
            if command.startswith("~/venv/bin/mdma resume"):
                return subprocess.CompletedProcess([], 0, "{}", "")
            return subprocess.CompletedProcess([], 0, "", "")

        return ssh

    def _running_handle(self) -> tuple[qemu.GuestHandle, subprocess.Popen]:
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        guest = qemu.GuestRecord(
            name="powerloss-vm",
            pid=child.pid,
            qmp_socket=self.path("pl.qmp"),
            disks=[self.path("dest.qcow2")],
        )
        return qemu.GuestHandle(guest=guest, locks=[]), child

    def _procedure(self, handle, ssh, relaunch):
        return powerloss.run_procedure(
            environment=ObjectEnvironment(),
            handle=handle,
            boundary="publication",
            start_command="start-import",
            import_log="/tmp/import.log",
            source_dir="/src",
            target_dir="/dest",
            marker_dir="/markers",
            relaunch=relaunch,
            ssh=ssh,
            poll_timeout=5.0,
            poll_interval=0.01,
        )

    def test_happy_path_observes_marker_stops_and_verifies_recovery(self) -> None:
        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle, self._fake_ssh(), lambda: handle
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(result["status"], "passed", result["scenarios"])
        self.assertEqual(statuses["powerloss.guest-live:publication"], "passed")
        self.assertEqual(statuses["powerloss.boundary:publication"], "passed")
        self.assertEqual(statuses["powerloss.abrupt-stop:publication"], "passed")
        self.assertEqual(statuses["powerloss.restart:publication"], "passed")
        self.assertEqual(statuses["powerloss.recovery:source-unchanged"], "passed")
        self.assertEqual(statuses["powerloss.recovery:no-overwrite"], "passed")
        self.assertEqual(
            statuses["powerloss.recovery:fresh-verification"], "passed"
        )
        self.assertEqual(
            statuses["powerloss.recovery:receipt-reconciliation"], "passed"
        )
        self.assertEqual(statuses["powerloss.report-scope"], "passed")

    def test_missing_marker_never_reports_a_fabricated_observation(self) -> None:
        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle, self._fake_ssh(marker_seen=False), lambda: handle
            )
        finally:
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.boundary:publication"], "failed")
        self.assertEqual(result["status"], "incomplete")
        # No recovery was claimed without an observed boundary.
        self.assertNotIn("powerloss.recovery:source-unchanged", statuses)
        # The guest was stopped to avoid leaking it.
        self.assertFalse(qemu._pid_alive(child.pid))

    def test_unproven_exit_aborts_and_keeps_the_locks_with_the_handle(self) -> None:
        handle, child = self._running_handle()
        try:
            with patch.object(
                qemu,
                "abrupt_stop",
                return_value={"stopped": True, "exit_observed": False, "detail": "no exit"},
            ):
                result = self._procedure(handle, self._fake_ssh(), lambda: handle)
        finally:
            # The real stop is restored here: never leak the child.
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.abrupt-stop:publication"], "failed")
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("unproven", result["detail"])
        self.assertNotIn("powerloss.restart:publication", statuses)

    def test_verify_failure_is_reported_after_the_restart(self) -> None:
        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle, self._fake_ssh(verify_rc=1), lambda: handle
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(
            statuses["powerloss.recovery:fresh-verification"], "failed"
        )
        self.assertEqual(result["status"], "incomplete")

    def test_guest_that_is_not_running_is_refused_up_front(self) -> None:
        guest = qemu.GuestRecord(name="dead-vm", pid=None, disks=[self.path("d.qcow2")])
        handle = qemu.GuestHandle(guest=guest, locks=[])
        result = self._procedure(handle, self._fake_ssh(), lambda: handle)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.guest-live:publication"], "failed")
        self.assertEqual(result["status"], "incomplete")


class ObjectEnvironment:
    """Minimal environment stand-in; the procedure only uses the ssh runner."""

    client = type("Client", (), {"host": "guest", "port": 22, "user": "t", "key": "k"})()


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
