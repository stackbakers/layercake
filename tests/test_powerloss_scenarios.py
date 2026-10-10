"""Abrupt-restart acceptance scenarios on the declared disposable client VM.

The environment is declared via a VM environment manifest
(``MDMA_VM_ENVIRONMENT``; see ``docs/test-environments.md``). The class
skips as a whole when no environment is declared; the strict ``powerloss``
suite already fails earlier in that case, so these skips never downgrade
required acceptance.

The suite takes over the ACTUALLY STARTED guest once, keeps its handle
(including the disk locks) for the whole class, ships the boundary harness
into the guest and drives one abrupt-restart procedure per boundary. The
handle returned by each procedure becomes the handle for the next one, so
a restarted guest can never be left behind with unreachable locks.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
import uuid

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(WORKSPACE, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import (  # noqa: E402
    powerloss,
    qemu,
    vmenv,
)
from testenv import report as evidence_report  # noqa: E402

from tests.helpers import BaseCase  # noqa: E402

HARNESS_SOURCE = os.path.join(WORKSPACE, "infra", "vm", "powerloss-harness.sh")


class _VmEnvironmentUnavailable(unittest.SkipTest):
    pass


def guest_name() -> str:
    return os.environ.get("MDMA_POWERLOSS_GUEST", "powerloss")


class PowerlossScenarioCase(BaseCase):
    environment = None
    ssh = None
    handle = None
    home = ""
    paths: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.environment = vmenv.load_environment(
                os.environ.get("MDMA_VM_ENVIRONMENT", "")
            )
        except vmenv.VmEnvironmentError as exc:
            raise _VmEnvironmentUnavailable(str(exc)) from exc
        # A plain function stored on the class would bind ``self`` when
        # accessed via an instance; keep it as a staticmethod so
        # ``self.ssh(command)`` calls it with the command only.
        cls.ssh = staticmethod(powerloss._default_ssh(cls.environment))
        fingerprint = cls.ssh(
            "~/venv/bin/python -c 'import hashlib,pathlib,mdma; "
            "p=pathlib.Path(mdma.__file__).parent; h=hashlib.sha256(); "
            "[(h.update(x.relative_to(p).as_posix().encode()),h.update(x.read_bytes())) "
            "for x in sorted(p.rglob(\"*.py\"))]; print(h.hexdigest())'"
        )
        if fingerprint.returncode != 0 or not fingerprint.stdout.strip():
            raise _VmEnvironmentUnavailable("cannot fingerprint the installed guest mdma source")
        cls.guest_code_sha256 = fingerprint.stdout.strip().splitlines()[-1]
        home = cls.ssh('printf %s "$HOME"')
        cls.home = home.stdout.strip() or "/home/mdmatest"
        cls.paths = powerloss.layout(
            os.environ.get("MDMA_VM_STATE", os.path.join(".run", "vm"))
        )
        try:
            powerloss.validate_layout(cls.paths)
        except powerloss.PowerlossEnvironmentError as exc:
            raise _VmEnvironmentUnavailable(str(exc)) from exc
        cls._ship_harness()
        cls.handle = cls._attach_guest()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.handle is not None:
            handle = cls.handle
            record = powerloss.finish(handle)
            cleanup_status = "complete" if record["locks_released"] else "retained"
            evidence_report.record_evidence(
                "powerloss-cleanup",
                "powerloss.cleanup",
                {
                    "status": cleanup_status,
                    "retained": record["retained"],
                    "locks_released": record["locks_released"],
                    "guest_identity": {
                        "name": handle.guest.name,
                        "pid": handle.guest.pid,
                        "process_start_ticks": handle.guest.process_start_ticks,
                    },
                    "action": record["detail"],
                },
            )
            if record["retained"]:
                print(f"powerloss teardown retained: {record['retained']}")
            cls.handle = None
        cls.environment = None
        cls.ssh = None

    # -- setup helpers ------------------------------------------------------

    @classmethod
    def _ship_harness(cls) -> None:
        with open(HARNESS_SOURCE, encoding="utf-8") as stream:
            content = stream.read()
        written = cls.ssh(
            f"cat > {cls.home}/powerloss-harness.sh <<'MDMAEOF'\n{content}MDMAEOF\n"
            f"chmod +x {cls.home}/powerloss-harness.sh"
        )
        if written.returncode != 0:
            raise _VmEnvironmentUnavailable(
                f"cannot ship the boundary harness into the guest: {written.stderr.strip()}"
            )

    @classmethod
    def _attach_guest(cls):
        """Take over the ACTUALLY started guest; skip when none is live."""
        name = guest_name()
        try:
            return qemu.reattach(name)
        except qemu.VmError as exc:
            raise _VmEnvironmentUnavailable(
                f"no live power-loss guest {name!r}: {exc}; start the disposable "
                "client VM with the documented QEMU tooling first"
            ) from exc

    def _prepare_source(self, boundary: str) -> str:
        """Create a FRESH, not-yet-imported source fixture for this boundary.

        Every scenario needs content that produces NEW target files: reusing
        an already imported source would leave the harness without a new
        path to observe (and the run would fail instead of proving the
        interruption). Pre-existing target files stay untouched and serve
        as the no-overwrite evidence.
        """
        source_dir = os.environ.get("MDMA_POWERLOSS_SOURCE")
        if source_dir:
            return source_dir
        token = uuid.uuid4().hex
        source_dir = f"{self.home}/powerloss-source-{boundary}-{token}"
        media = f"{source_dir}/DCIM/{boundary}.ARW"
        payload = f"powerloss-{boundary}-payload-{token}"
        prepared = self.ssh(
            f"rm -rf {source_dir} && mkdir -p {source_dir}/DCIM && "
            f"printf '%s' '{payload}' > {media} && sync -f {media}"
        )
        if prepared.returncode != 0:
            raise _VmEnvironmentUnavailable(
                f"cannot prepare the {boundary} source fixture: {prepared.stderr.strip()}"
            )
        return source_dir

    # -- procedure driver ---------------------------------------------------

    def _procedure(self, boundary: str) -> dict:
        run_id = powerloss.new_run_id()
        marker_dir = os.environ.get(
            "MDMA_POWERLOSS_MARKER_DIR", f"{self.home}/powerloss-runs/markers"
        )
        source_dir = self._prepare_source(boundary)
        # Controller disk paths may be absolute and do not exist in the guest.
        results_dir = f"{self.home}/powerloss-runs/results"
        import_log = f"{results_dir}/import-{boundary}-{run_id}.log"
        harness_log = f"{results_dir}/harness-{boundary}-{run_id}.log"
        prepared = self.ssh(f"mkdir -p {results_dir} {marker_dir}")
        if prepared.returncode != 0:
            raise _VmEnvironmentUnavailable(
                f"cannot prepare guest harness paths: {prepared.stderr.strip()}"
            )
        # The harness must run ASYNCHRONOUSLY: it holds the guest at the
        # selected boundary so the controller's abrupt stop interrupts a
        # genuinely in-flight import instead of one that already finished.
        start_command = powerloss.harness_start_command(
            harness=f"{self.home}/powerloss-harness.sh",
            run_id=run_id,
            boundary=boundary,
            source=source_dir,
            marker_dir=marker_dir,
            target=self.environment.client.mount,
            import_log=import_log,
            harness_log=harness_log,
            mdma=f"{self.home}/venv/bin/mdma",
        )
        storage_stack = self._storage_stack()
        result = powerloss.run_procedure(
            self.environment,
            self.handle,
            boundary,
            start_command=start_command,
            import_log=import_log,
            source_dir=source_dir,
            target_dir=self.environment.client.mount,
            marker_dir=marker_dir,
            run_id=run_id,
            relaunch=lambda: qemu.relaunch(guest_name()),
            storage_stack=storage_stack,
        )
        # The restarted guest (and its locks) stays with the suite.
        self.__class__.handle = result["handle"]
        evidence_report.record_evidence(
            f"powerloss-{boundary}", f"powerloss.{boundary}",
            {
                "boundary": result["boundary"],
                "storage_stack": result["storage_stack"],
                "guest_pid": result["handle"].guest.pid,
                "disks": [os.path.basename(path) for path in result["handle"].guest.disks],
                "guest_code_sha256": self.guest_code_sha256,
                "scenarios": [
                    {"id": item["id"], "status": item["status"], "detail": item.get("detail", "")}
                    for item in result["scenarios"]
                ],
                "recovery": result["recovery"],
            },
        )
        return result

    def _storage_stack(self) -> dict:
        """Measure live target/state mounts and each persistent image format."""
        mounts = self.ssh(
            "printf 'TARGET\\t'; findmnt -n -T /srv/mdma-target -o TARGET,SOURCE,FSTYPE; "
            "printf 'STATE\\t'; findmnt -n -T ~/.local/state -o TARGET,SOURCE,FSTYPE"
        )
        if mounts.returncode != 0:
            raise _VmEnvironmentUnavailable(
                f"cannot inspect target/state filesystems: {mounts.stderr.strip()}"
            )
        mount_rows = {}
        for line in mounts.stdout.splitlines():
            tag, _, value = line.partition("\t")
            fields = value.split()
            if tag in ("TARGET", "STATE") and len(fields) == 3:
                mount_rows[tag.lower()] = {
                    "mountpoint": fields[0], "source": fields[1], "filesystem": fields[2]
                }
        if set(mount_rows) != {"target", "state"}:
            raise _VmEnvironmentUnavailable("target/state filesystem evidence is incomplete")

        formats = {}
        for disk in self.handle.guest.disks:
            measured = subprocess.run(
                # The guest owns a write lock while it is running.  `-U`
                # allows qemu-img's read-only format inspection alongside
                # that owner; it does not grant this process write access.
                ["qemu-img", "info", "--force-share", "--output=json", disk],
                capture_output=True,
                text=True,
                check=False,
            )
            if measured.returncode != 0:
                raise _VmEnvironmentUnavailable(
                    f"cannot inspect persistent disk image {os.path.basename(disk)}"
                )
            image_format = json.loads(measured.stdout).get("format")
            if not image_format:
                raise _VmEnvironmentUnavailable(
                    f"disk image format is absent for {os.path.basename(disk)}"
                )
            formats[os.path.basename(disk)] = image_format
        drive_mapping = [
            os.path.basename(arg.split("=", 1)[1].split(",", 1)[0])
            for arg in self.handle.guest.argv
            if arg.startswith("file=")
        ]
        if not formats or len(drive_mapping) != len(self.handle.guest.disks):
            raise _VmEnvironmentUnavailable("persistent QEMU disk mapping is incomplete")
        return {
            "filesystem": mount_rows,
            "disk_mapping": {
                "qemu_drive_order": drive_mapping,
                "guest_mounts": mount_rows,
            },
            "disk_formats": formats,
            "accelerator": self.handle.guest.accelerator,
            "cache_mode": self.handle.guest.cache_mode,
        }

    # -- scenarios ----------------------------------------------------------

    def test_layout_is_persistent_and_complete(self) -> None:
        powerloss.validate_layout(self.paths)
        self.assertIn("destination_disk", self.paths)
        self.assertIn("state_disk", self.paths)
        self.assertIn("source_dir", self.paths)

    def test_abrupt_restart_at_publication_boundary(self) -> None:
        result = self._procedure("publication")
        statuses = {s["id"]: s["status"] for s in result["scenarios"]}
        # The overall outcome and EVERY required recovery step must pass -
        # a boundary test must never pass with incomplete recovery.
        self.assertEqual(result["status"], "passed", result["scenarios"])
        required = (
            "powerloss.guest-live:publication",
            "powerloss.measure:source-before",
            "powerloss.measure:target-before",
            "powerloss.boundary:publication",
            "powerloss.abrupt-stop:publication",
            "powerloss.restart:publication",
            "powerloss.recovery:source-unchanged",
            "powerloss.recovery:no-overwrite",
            "powerloss.recovery:fresh-verification",
            "powerloss.recovery:receipt-reconciliation",
            "powerloss.report-scope",
        )
        for scenario_id in required:
            self.assertEqual(statuses.get(scenario_id), "passed", (scenario_id, statuses))
        # The restarted guest is handed over to the next scenario.
        self.assertIsNotNone(result["handle"])
        self.assertEqual(result["handle"], self.handle)

    def test_abrupt_restart_at_target_receipt_boundary(self) -> None:
        result = self._procedure("target-receipt")
        self.assertEqual(result["status"], "passed", result["scenarios"])

    def test_abrupt_restart_at_local_commit_boundary(self) -> None:
        result = self._procedure("local-commit")
        self.assertEqual(result["status"], "passed", result["scenarios"])


if __name__ == "__main__":
    unittest.main()
