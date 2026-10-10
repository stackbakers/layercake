"""Unit tests for VM lifecycle tooling: QMP, locks, manifests, scenarios."""

from __future__ import annotations

import io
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

        def fake_ours(guest):
            return alive[guest.pid][1]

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
    def test_tagged_unrelated_process_is_preserved_by_vm_stop(self) -> None:
        from testenv import vm_provision

        child = subprocess.Popen([
            sys.executable, "-c", "import time; time.sleep(30)",
            "qemu", f"{qemu.PROCESS_TAG}-unrelated",
        ])
        state_root = self.path("state")
        disk = self.path("disk.qcow2")
        write(disk.encode(), b"preserve disk")
        guest = qemu.GuestRecord(
            name="powerloss", pid=child.pid, disks=[disk], qmp_socket=self.path("qmp.sock"),
            argv=[qemu.QEMU_BINARY, "-name", f"{qemu.PROCESS_TAG}-powerloss"],
        )
        manifest = qemu.write_manifest(guest, state_root)
        try:
            with self.assertRaises(qemu.VmError):
                vm_provision.main(["stop", "--state", state_root])
            self.assertIsNone(child.poll())
            self.assertTrue(os.path.isfile(manifest))
            with open(disk, "rb") as stream:
                self.assertEqual(stream.read(), b"preserve disk")
        finally:
            child.terminate()
            child.wait(timeout=10)

    def test_changed_generation_is_rejected_even_with_identical_arguments(self) -> None:
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        identity = qemu._process_identity(child.pid)
        guest = qemu.GuestRecord(
            name="owned", pid=child.pid, argv=child.args,
            process_start_ticks=identity["process_start_ticks"] + 1,
            boot_id=identity["boot_id"],
        )
        try:
            with self.assertRaisesRegex(qemu.VmError, "ownership is uncertain"):
                qemu.abrupt_stop(child.pid, guest=guest)
            self.assertIsNone(child.poll())
            guest.process_start_ticks = identity["process_start_ticks"]
            guest.boot_id = "different host boot"
            self.assertFalse(qemu._process_is_ours(guest))
        finally:
            child.terminate()
            child.wait(timeout=10)

    def test_zombie_leader_with_a_live_io_thread_is_still_alive(self) -> None:
        with (
            patch.object(qemu.os, "kill"),
            patch.object(qemu.os, "listdir", return_value=["42", "43"]),
            patch("builtins.open", side_effect=[
                io.BytesIO(b"42 (qemu) Z 0"),
                io.BytesIO(b"42 (qemu) Z 0"),
                io.BytesIO(b"43 (qemu-io) D 0"),
            ]),
        ):
            self.assertTrue(qemu._pid_alive(42))

    def test_zombie_leader_with_only_dead_threads_has_exited(self) -> None:
        with (
            patch.object(qemu.os, "kill"),
            patch.object(qemu.os, "listdir", return_value=["42", "43"]),
            patch("builtins.open", side_effect=[
                io.BytesIO(b"42 (qemu) Z 0"),
                io.BytesIO(b"42 (qemu) Z 0"),
                io.BytesIO(b"43 (qemu-io) X 0"),
            ]),
        ):
            self.assertFalse(qemu._pid_alive(42))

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

    def test_verified_legacy_manifest_is_upgraded_before_stop(self) -> None:
        guest = self._guest("legacy-vm")
        state_root = self.path("state")
        with patch.object(qemu, "QmpClient", self._running_qmp_stub()):
            handle = qemu.launch(
                guest, state_root=state_root,
                qemu_argv=[sys.executable, "-c", "import time; time.sleep(30)"],
            )
        start_ticks = guest.process_start_ticks
        guest.process_start_ticks = None
        guest.boot_id = ""
        qemu.write_manifest(guest, state_root)
        handle.release_locks()
        try:
            reacquired = qemu.reattach("legacy-vm", state_root=state_root)
            loaded = qemu.load_manifest("legacy-vm", state_root)
            self.assertEqual(loaded.process_start_ticks, start_ticks)
            self.assertTrue(loaded.boot_id)
            self.assertTrue(qemu.stop_guest(reacquired, state_root=state_root)["exit_observed"])
        finally:
            qemu.abrupt_stop(guest.pid)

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


class NfsOutageScenarioCase(BaseCase):
    """The outage and soft-mount scenarios check real prerequisites and mdma."""

    def _environment(self):
        server = vmenv.Guest(
            role="server",
            host="server",
            port=22,
            user="root",
            key="k",
            archive="/srv/archive",
        )
        client = vmenv.Guest(
            role="client",
            host="client",
            port=22,
            user="root",
            key="k",
            mount="/mnt/archive",
        )
        return vmenv.VmEnvironment(
            server=server, client=client, controller_mode="host", source="unit"
        )

    # -- soft mount --------------------------------------------------------

    def test_soft_mount_precondition_failure_prevents_acceptance(self) -> None:
        failure = subprocess.CompletedProcess([], 32, "", "permission denied")
        with patch.object(nfs_scenarios, "_client_command", return_value=failure):
            result = nfs_scenarios.soft_mount_rejected_scenario(
                self._environment(), lambda _mount: None
            )
        self.assertEqual(result["status"], "failed")
        self.assertIn("precondition", result["detail"])

    def test_soft_mount_accepted_by_mdma_fails(self) -> None:
        ok = subprocess.CompletedProcess([], 0, "", "")
        accepted = subprocess.CompletedProcess([], 0, "{}", "")
        with patch.object(nfs_scenarios, "_client_command", return_value=ok):
            result = nfs_scenarios.soft_mount_rejected_scenario(
                self._environment(), lambda _mount: accepted
            )
        self.assertEqual(result["status"], "failed")
        self.assertIn("ACCEPTED", result["detail"])

    def test_soft_mount_rejected_for_an_unrelated_reason_fails(self) -> None:
        ok = subprocess.CompletedProcess([], 0, "", "")
        unrelated = subprocess.CompletedProcess([], 2, "", "route mapping mismatch")
        with patch.object(nfs_scenarios, "_client_command", return_value=ok):
            result = nfs_scenarios.soft_mount_rejected_scenario(
                self._environment(), lambda _mount: unrelated
            )
        self.assertEqual(result["status"], "failed")
        self.assertIn("not the soft mount", result["detail"])

    def test_soft_mount_rejected_for_the_soft_policy_passes(self) -> None:
        ok = subprocess.CompletedProcess([], 0, "", "")
        rejected = subprocess.CompletedProcess(
            [], 3, "", "soft mounts are not supported for imports"
        )
        with patch.object(nfs_scenarios, "_client_command", return_value=ok):
            result = nfs_scenarios.soft_mount_rejected_scenario(
                self._environment(), lambda _mount: rejected
            )
        self.assertEqual(result["status"], "passed")

    # -- hard-mount outage -------------------------------------------------

    class _Worker:
        def __init__(self, finish_after_calls: int | None, returncode: int = 0):
            self.calls = 0
            self.finish_after_calls = finish_after_calls
            self.returncode = returncode

        def poll_fn(self) -> bool:
            self.calls += 1
            if self.finish_after_calls is None:
                return False
            return self.calls > self.finish_after_calls

        def result(self):
            return subprocess.CompletedProcess([], self.returncode, "{}", "")

    def _run_outage(self, worker, recovery_ok: bool = True):
        clock_values = iter(float(i) for i in range(0, 10000))
        with patch.object(nfs_scenarios.qemu, "qmp_suspend"), patch.object(
            nfs_scenarios.qemu, "qmp_resume"
        ):
            return nfs_scenarios.hard_mount_outage_scenario(
                self._environment(),
                "/run/server.qmp",
                lambda: worker,
                recovery_probe=lambda: subprocess.CompletedProcess(
                    [], 0 if recovery_ok else 1, "", ""
                ),
                block_seconds=1.0,
                recovery_timeout=1.0,
                clock=lambda: next(clock_values),
                sleep=lambda _seconds: None,
            )

    def test_worker_that_finishes_during_the_outage_fails(self) -> None:
        result = self._run_outage(self._Worker(finish_after_calls=0))
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(result["status"], "failed")
        self.assertEqual(
            statuses["nfs.hard-mount-outage:blocked-during-outage"], "failed"
        )
        self.assertIn(
            "no hard-mount dependency",
            next(
                s["detail"]
                for s in result["scenarios"]
                if s["id"] == "nfs.hard-mount-outage:blocked-during-outage"
            ),
        )
        self.assertIn("no blocking observed", result["detail"])

    def test_worker_exit_code_and_recovery_are_checked(self) -> None:
        result = self._run_outage(self._Worker(finish_after_calls=1))
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(result["status"], "passed", result["scenarios"])
        self.assertEqual(statuses["nfs.hard-mount-outage:worker-exit-code"], "passed")
        self.assertEqual(statuses["nfs.hard-mount-outage:recovery"], "passed")

    def test_nonzero_worker_exit_fails_acceptance(self) -> None:
        result = self._run_outage(self._Worker(finish_after_calls=1, returncode=3))
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(result["status"], "failed")
        self.assertEqual(
            statuses["nfs.hard-mount-outage:worker-exit-code"], "failed"
        )

    def test_never_exiting_worker_reports_retained_ownership(self) -> None:
        result = self._run_outage(self._Worker(finish_after_calls=None))
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(result["status"], "failed")
        self.assertEqual(statuses["nfs.hard-mount-outage:worker-exit"], "failed")
        self.assertIn("never", result["scenarios"][-1]["detail"])

    def test_failed_fresh_verification_after_recovery_fails(self) -> None:
        result = self._run_outage(self._Worker(finish_after_calls=1), recovery_ok=False)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(result["status"], "failed")
        self.assertEqual(statuses["nfs.hard-mount-outage:recovery"], "failed")

    def test_worker_start_failure_still_resumes_the_server(self) -> None:
        resumed: list[str] = []

        def exploding_worker():
            raise OSError("cannot spawn the worker")

        with patch.object(nfs_scenarios.qemu, "qmp_suspend"), patch.object(
            nfs_scenarios.qemu, "qmp_resume", side_effect=lambda socket: resumed.append(socket)
        ):
            with self.assertRaises(OSError):
                nfs_scenarios.hard_mount_outage_scenario(
                    self._environment(), "/run/server.qmp", exploding_worker
                )
        # A failed worker start must NEVER leave the server frozen.
        self.assertEqual(resumed, ["/run/server.qmp"])

    # -- missing mount -----------------------------------------------------

    def test_missing_mount_removes_and_restores_the_client_mount(self) -> None:
        calls: list[str] = []

        def fake_client_command(_environment, command, timeout=30.0):
            calls.append(command)
            if command.startswith("sudo -n umount"):
                return subprocess.CompletedProcess([], 0, "", "")
            if command.startswith("findmnt -kn -- "):
                # After the umount the mount is absent; after the remount it
                # is present again (the check runs twice).
                present = sum(1 for c in calls if c.startswith("findmnt")) > 1
                return subprocess.CompletedProcess(
                    [], 0 if present else 1, "nfs4 rw,hard\n" if present else "", ""
                )
            return subprocess.CompletedProcess([], 0, "", "")

        rejected = subprocess.CompletedProcess([], 2, "", "mount missing")
        with patch.object(
            nfs_scenarios, "_client_command", side_effect=fake_client_command
        ):
            result = nfs_scenarios.missing_mount_scenario(
                self._environment(), lambda: rejected
            )
        self.assertEqual(result["status"], "passed", result["detail"])
        self.assertTrue(any(command.startswith("sudo -n umount") for command in calls))
        self.assertTrue(any(command.startswith("sudo -n mount -t nfs4") for command in calls))

    def test_missing_mount_fails_when_the_export_cannot_be_unmounted(self) -> None:
        failure = subprocess.CompletedProcess([], 1, "", "target is busy")
        with patch.object(nfs_scenarios, "_client_command", return_value=failure):
            result = nfs_scenarios.missing_mount_scenario(
                self._environment(), lambda: subprocess.CompletedProcess([], 0, "", "")
            )
        self.assertEqual(result["status"], "failed")
        self.assertIn("precondition", result["detail"])

    def test_missing_mount_fails_when_the_mount_survives_and_mdma_succeeds(self) -> None:
        def fake_client_command(_environment, command, timeout=30.0):
            if command.startswith("findmnt"):
                return subprocess.CompletedProcess([], 0, "nfs4 rw,hard\n", "")
            return subprocess.CompletedProcess([], 0, "", "")

        success = subprocess.CompletedProcess([], 0, "{}", "")
        with patch.object(
            nfs_scenarios, "_client_command", side_effect=fake_client_command
        ):
            result = nfs_scenarios.missing_mount_scenario(
                self._environment(), lambda: success
            )
        self.assertEqual(result["status"], "failed")
        self.assertIn("still present", result["detail"])


class HarnessContractCase(BaseCase):
    """The shipped harness must keep its proven contract."""

    def test_harness_validates_the_selected_boundary_durably(self) -> None:
        path = os.path.join(WORKSPACE, "infra", "vm", "powerloss-harness.sh")
        with open(path, encoding="utf-8") as stream:
            content = stream.read()
        for token in (
            "MDMA_STATE_DB",
            "MDMA_PERSISTENCE_BARRIER",
            "MDMA_PERSISTENCE_BARRIER_DIR",
            ".reached",
            "receipted_groups",
            "receipt_files",
            "job_status",
            "confirm_stop",
            "reject_unconfirmed",
            "comm -13",
            "SIGSTOP",
        ):
            self.assertIn(token, content, token)
        # The boundary directory is derived from the run-scoped marker path.
        self.assertIn('barrier_dir="$run_dir/barrier"', content)
        # The boundary is signalled by the persistence operation itself, not
        # inferred from a file that merely appeared.
        self.assertIn('MDMA_PERSISTENCE_BARRIER="$boundary"', content)
        # Publication rejects ANY persisted receipt or local commit (both
        # counters must be zero); the receipt boundary requires EXACTLY ONE
        # uncommitted receipt.
        self.assertIn(
            'if [ "$receipts" != "0" ] || [ "$committed" != "0" ]; then', content
        )
        self.assertIn("expected=$((committed + 1))", content)
        # The marker is written AFTER the confirmed stop, never before.
        stop_index = content.index("confirm_stop \"$import_pid\"")
        marker_index = content.index('write_marker publication held')
        self.assertLess(stop_index, marker_index)


class PowerlossProcedureCase(BaseCase):
    """The procedure observes real markers and verifies recovery."""

    DIGEST = "a" * 64

    def _fake_ssh(
        self,
        marker_seen: bool = True,
        verify_rc: int = 0,
        resume_rc: int = 0,
        measure_ok: bool = True,
        job_id: str = "job-1",
        token: str = "held",
        unconfirmed: bool = False,
        job_id_via_marker_dir: bool = True,
    ):
        """Fake guest transport with the harness marker contract.

        Markers carry the confirmation token on their second line; the
        job id is read from the run-scoped marker directory (captured
        durably before the boundary) with the import log as fallback.
        """

        def ssh(command: str, timeout: float = 120.0) -> subprocess.CompletedProcess:
            if command.startswith("rm -f ") or command.startswith("rm -rf "):
                return subprocess.CompletedProcess([], 0, "", "")
            if command.startswith("cat -- "):
                path = command[len("cat -- "):].split(" 2>/dev/null")[0].strip().strip("'")
                if path.endswith(".unconfirmed"):
                    if unconfirmed:
                        return subprocess.CompletedProcess([], 0, "run\nunconfirmed\n", "")
                    return subprocess.CompletedProcess([], 1, "", "")
                if path.endswith("/job-id"):
                    if job_id_via_marker_dir and job_id:
                        return subprocess.CompletedProcess([], 0, f"{job_id}\n", "")
                    return subprocess.CompletedProcess([], 1, "", "")
                if not marker_seen:
                    return subprocess.CompletedProcess([], 1, "", "")
                return subprocess.CompletedProcess(
                    [], 0, f"run-1\n{token}\nnew media file: ./x.ARW\n", ""
                )
            if command.startswith("test -f "):
                return subprocess.CompletedProcess([], 0 if marker_seen else 1, "", "")
            if "sha256sum" in command:
                if not measure_ok:
                    return subprocess.CompletedProcess([], 1, "", "measurement failed")
                return subprocess.CompletedProcess(
                    [], 0, f"{self.DIGEST}  ./DCIM/DSC0001.ARW\n", ""
                )
            if "grep -o" in command:
                return subprocess.CompletedProcess([], 0, f'"job_id": "{job_id}"', "")
            if command.startswith("~/venv/bin/mdma verify"):
                return subprocess.CompletedProcess([], verify_rc, "{}", "")
            if command.startswith("~/venv/bin/mdma resume"):
                return subprocess.CompletedProcess([], resume_rc, "{}", "")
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
        identity = qemu._process_identity(child.pid)
        guest.argv = child.args
        guest.process_start_ticks = identity["process_start_ticks"]
        guest.boot_id = identity["boot_id"]
        return qemu.GuestHandle(guest=guest, locks=[]), child

    def _procedure(self, handle, ssh, relaunch, **overrides):
        arguments = dict(
            environment=ObjectEnvironment(),
            handle=handle,
            boundary="publication",
            start_command="start-import",
            import_log="/tmp/import.log",
            source_dir="/src",
            target_dir="/dest",
            marker_dir=os.path.join(self.root, "markers"),
            relaunch=relaunch,
            ssh=ssh,
            poll_timeout=5.0,
            poll_interval=0.01,
        )
        arguments.update(overrides)
        return powerloss.run_procedure(**arguments)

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

    def test_failed_receipt_reconciliation_is_reported(self) -> None:
        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle, self._fake_ssh(resume_rc=5), lambda: handle
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(
            statuses["powerloss.recovery:receipt-reconciliation"], "failed"
        )
        # The boundary tests require the overall outcome, so an incomplete
        # reconciliation can never be reported as a passed boundary.
        self.assertEqual(result["status"], "incomplete")

    def test_guest_that_is_not_running_is_refused_up_front(self) -> None:
        guest = qemu.GuestRecord(name="dead-vm", pid=None, disks=[self.path("d.qcow2")])
        handle = qemu.GuestHandle(guest=guest, locks=[])
        result = self._procedure(handle, self._fake_ssh(), lambda: handle)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.guest-live:publication"], "failed")
        self.assertEqual(result["status"], "incomplete")

    def test_unconfirmed_marker_is_rejected(self) -> None:
        """A marker without the confirmation token proves no interrupt."""
        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle,
                self._fake_ssh(token="unconfirmed", unconfirmed=True),
                lambda: handle,
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.boundary:publication"], "failed")
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("unproven", result["detail"])
        # No recovery claim may follow an unconfirmed boundary.
        self.assertNotIn("powerloss.restart:publication", statuses)

    def test_local_commit_boundary_requires_the_exited_token(self) -> None:
        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle,
                self._fake_ssh(token="exited"),
                lambda: handle,
                boundary="local-commit",
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.boundary:local-commit"], "passed")

    def test_job_id_is_taken_from_the_marker_directory_before_the_log(self) -> None:
        """Recovery must not depend on the CLI's end-of-run JSON output."""
        handle, child = self._running_handle()
        seen: list[str] = []
        base_ssh = self._fake_ssh(job_id="job-durable")

        def ssh(command: str, timeout: float = 120.0):
            seen.append(command)
            return base_ssh(command, timeout)

        try:
            result = self._procedure(handle, ssh, lambda: handle)
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.recovery:fresh-verification"], "passed")
        self.assertTrue(any("job-id" in command for command in seen), seen)
        # The durable job id (marker directory) was used for verification.
        self.assertTrue(
            any("mdma verify job-durable" in command for command in seen), seen
        )

    def test_failed_hash_measurements_never_prove_an_unchanged_source(self) -> None:
        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle, self._fake_ssh(measure_ok=False), lambda: handle
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.measure:source-before"], "failed")
        self.assertEqual(statuses["powerloss.measure:target-before"], "failed")
        self.assertEqual(result["status"], "incomplete")
        # No recovery claim may be derived from broken measurements.
        self.assertNotIn("powerloss.recovery:source-unchanged", statuses)

    def test_result_hands_the_restarted_handle_back_to_the_caller(self) -> None:
        handle, child = self._running_handle()
        restarted = qemu.GuestHandle(guest=handle.guest, locks=[])
        try:
            result = self._procedure(handle, self._fake_ssh(), lambda: restarted)
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        # The caller owns the restarted guest (and its locks) after the run.
        self.assertIs(result["handle"], restarted)

    def test_finish_stops_the_guest_and_releases_the_locks(self) -> None:
        handle, child = self._running_handle()
        disk_path = self.path("lockdisk.qcow2")
        write(disk_path.encode(), b"")
        handle.locks = [qemu.DiskLock(disk_path)]
        handle.locks[0].acquire()
        try:
            record = powerloss.finish(handle, state_root=self.path("state"))
        finally:
            child.wait(timeout=10)
        self.assertTrue(record["exit_observed"])
        self.assertTrue(record["locks_released"])
        self.assertEqual(record["retained"], [])
        # The disk is free for the next writer.
        with qemu.DiskLock(disk_path):
            pass

    def test_markers_are_scoped_to_the_current_run(self) -> None:
        marker_dir = os.path.join(self.root, "markers")
        stale = powerloss.marker_path(marker_dir, "publication", "old-run")
        os.makedirs(os.path.dirname(stale))
        with open(stale, "w", encoding="utf-8") as stream:
            stream.write("stale\n")
        seen: list[str] = []
        base_ssh = self._fake_ssh()

        def ssh(command: str, timeout: float = 120.0):
            seen.append(command)
            if command.startswith("test -f "):
                # The stale marker is NOT at the current run's path.
                return subprocess.CompletedProcess([], 1, "", "")
            if command.startswith("cat -- ") and "current-run" in command:
                # Reading the current run's marker finds nothing either: the
                # observation must never fall back to a stale run.
                return subprocess.CompletedProcess([], 1, "", "")
            return base_ssh(command, timeout)

        handle, child = self._running_handle()
        try:
            result = self._procedure(
                handle, ssh, lambda: handle, run_id="current-run"
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        self.assertEqual(statuses["powerloss.boundary:publication"], "failed")
        # The polling used the current run's path, not the stale one.
        self.assertTrue(
            any("current-run/publication" in command for command in seen),
            seen,
        )
        self.assertFalse(any("old-run/publication" in command for command in seen))


    def test_procedure_clears_stale_handshake_and_marker_files(self) -> None:
        seen: list[str] = []
        base_ssh = self._fake_ssh()

        def ssh(command: str, timeout: float = 120.0):
            seen.append(command)
            return base_ssh(command, timeout)

        marker_dir = os.path.join(self.root, "markers")
        handle, child = self._running_handle()
        try:
            powerloss.run_procedure(
                environment=ObjectEnvironment(),
                handle=handle,
                boundary="publication",
                start_command="start-import",
                import_log="/tmp/import.log",
                source_dir="/src",
                target_dir="/dest",
                marker_dir=marker_dir,
                relaunch=lambda: handle,
                run_id="run-9",
                ssh=ssh,
                poll_timeout=0.2,
                poll_interval=0.01,
            )
        finally:
            qemu.abrupt_stop(child.pid)
            child.wait(timeout=10)
        cleanup = [command for command in seen if "rm -rf" in command]
        self.assertTrue(cleanup, seen)
        self.assertIn(powerloss.barrier_directory(marker_dir, "run-9"), cleanup[0])


class ObjectEnvironment:
    """Minimal environment stand-in; the procedure only uses the ssh runner."""

    client = type("Client", (), {"host": "guest", "port": 22, "user": "t", "key": "k"})()


class PowerlossHelperCase(BaseCase):
    def test_guest_harness_paths_do_not_use_absolute_controller_storage(self) -> None:
        from types import SimpleNamespace

        from tests.test_powerloss_scenarios import PowerlossScenarioCase

        case = PowerlossScenarioCase()
        case.home = "/home/mdmatest"
        case.paths = powerloss.layout("/controller/storage")
        case.environment = SimpleNamespace(client=SimpleNamespace(mount="/srv/archive"))
        case.guest_code_sha256 = "a" * 64
        success = subprocess.CompletedProcess([], 0, "", "")
        mock_handle = SimpleNamespace(
            guest=SimpleNamespace(
                pid=123,
                disks=["/state/os.qcow2"],
                name="powerloss",
                process_start_ticks=456,
            )
        )
        mock_result = {
            "boundary": "publication",
            "storage_stack": {"accelerator": "kvm", "cache_mode": "none"},
            "handle": mock_handle,
            "scenarios": [],
            "recovery": "verified",
        }
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(case, "_prepare_source", return_value="/home/mdmatest/source"),
            patch.object(case, "ssh", return_value=success) as ssh,
            patch.object(PowerlossScenarioCase, "handle", None),
            patch.object(powerloss, "run_procedure", return_value=mock_result) as procedure,
        ):
            case._procedure("publication")
        self.assertIn("/home/mdmatest/powerloss-runs", ssh.call_args.args[0])
        arguments = procedure.call_args.kwargs
        self.assertEqual(arguments["marker_dir"], "/home/mdmatest/powerloss-runs/markers")
        self.assertTrue(arguments["import_log"].startswith("/home/mdmatest/powerloss-runs/"))
        self.assertNotIn("/controller/storage", arguments["start_command"])

    def test_unwritable_guest_harness_directory_fails_before_start(self) -> None:
        from tests.test_powerloss_scenarios import (
            PowerlossScenarioCase,
            _VmEnvironmentUnavailable,
        )

        case = PowerlossScenarioCase()
        case.home = "/home/mdmatest"
        failure = subprocess.CompletedProcess([], 1, "", "permission denied")
        with (
            patch.object(case, "_prepare_source", return_value="/home/mdmatest/source"),
            patch.object(case, "ssh", return_value=failure),
            patch.object(powerloss, "run_procedure") as procedure,
        ):
            with self.assertRaisesRegex(_VmEnvironmentUnavailable, "permission denied"):
                case._procedure("publication")
        procedure.assert_not_called()

    def test_barrier_directory_matches_the_shipped_harness(self) -> None:
        # The controller and the harness must agree on one handshake path.
        barrier = powerloss.barrier_directory("/data/markers", "run-1")
        self.assertEqual(barrier, os.path.join("/data/markers", "run-1", "barrier"))
        with open(
            os.path.join(WORKSPACE, "infra", "vm", "powerloss-harness.sh"),
            encoding="utf-8",
        ) as stream:
            content = stream.read()
        self.assertIn('barrier_dir="$run_dir/barrier"', content)

    def test_harness_start_command_is_asynchronous_and_carries_the_boundary(self) -> None:
        command = powerloss.harness_start_command(
            harness="/home/t/powerloss-harness.sh",
            run_id="run-1",
            boundary="target-receipt",
            source="/home/t/source",
            marker_dir="/data/markers",
            target="/mnt/archive",
            import_log="/data/import.log",
            harness_log="/data/harness.log",
            mdma="/home/t/venv/bin/mdma",
        )
        # Backgrounded: the controller must not block until the import ends.
        self.assertTrue(command.startswith("nohup "))
        self.assertTrue(command.endswith("& echo $!"))
        self.assertIn("'target-receipt'", command)
        self.assertIn(" import ", command)
        self.assertIn("/home/t/source", command)
        with self.assertRaises(powerloss.PowerlossEnvironmentError):
            powerloss.harness_start_command(
                harness="h",
                run_id="r",
                boundary="not-a-boundary",
                source="s",
                marker_dir="m",
                target="t",
                import_log="l",
                harness_log="hl",
            )

    def test_static_ssh_helper_is_not_bound_to_the_instance(self) -> None:
        """A runner stored via staticmethod receives the command only."""
        calls: list[tuple] = []

        def runner(command: str, timeout: float = 120.0):
            calls.append((command, timeout))
            return subprocess.CompletedProcess([], 0, "", "")

        class Holder:
            ssh = staticmethod(runner)

            def use(self):
                return self.ssh("echo $HOME")

        self.assertEqual(Holder().use().returncode, 0)
        self.assertEqual(calls, [("echo $HOME", 120.0)])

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
