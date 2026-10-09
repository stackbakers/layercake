"""Abrupt-restart acceptance scenarios on the declared disposable client VM.

The environment is declared via a VM environment manifest
(``MDMA_VM_ENVIRONMENT``; see ``docs/test-environments.md``). The class
skips as a whole when no environment is declared; the strict ``powerloss``
suite already fails earlier in that case, so these skips never downgrade
required acceptance.

Each scenario drives ``scripts/testenv/powerloss.run_procedure`` against
one interruption boundary: the in-guest harness runs the import in the
background and writes boundary markers on the persistent test disks while
this controller abruptly stops the guest without guest shutdown, restarts
the same disks and verifies recovery independently.
"""

from __future__ import annotations

import os
import sys
import unittest

SCRIPTS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"
)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import powerloss, vmenv  # noqa: E402

from tests.helpers import BaseCase  # noqa: E402


class _VmEnvironmentUnavailable(unittest.SkipTest):
    pass


class PowerlossScenarioCase(BaseCase):
    environment = None

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.environment = vmenv.load_environment(
                os.environ.get("MDMA_VM_ENVIRONMENT", "")
            )
        except vmenv.VmEnvironmentError as exc:
            raise _VmEnvironmentUnavailable(str(exc)) from exc

    @classmethod
    def tearDownClass(cls) -> None:
        cls.environment = None

    def _guest_record(self):
        from testenv import qemu

        paths = powerloss.layout(
            os.environ.get("MDMA_VM_STATE", os.path.join(".run", "vm"))
        )
        powerloss.validate_layout(paths)
        return qemu.GuestRecord(
            name=self._guest_name(),
            qmp_socket=os.path.join(paths["marker_dir"], "powerloss.qmp"),
            disks=[paths["destination_disk"], paths["state_disk"]],
        )

    @staticmethod
    def _guest_name() -> str:
        return os.environ.get("MDMA_POWERLOSS_GUEST", "powerloss")

    def _live_guest(self):
        """Take over the ACTUALLY started guest; skip when none is live."""
        from testenv import qemu

        try:
            return qemu.reattach(self._guest_name())
        except qemu.VmError as exc:
            raise _VmEnvironmentUnavailable(
                f"no live power-loss guest {self._guest_name()!r}: {exc}; "
                "start the disposable client VM with the documented QEMU tooling first"
            ) from exc

    def _procedure(self, boundary: str) -> dict:
        from testenv import qemu

        paths = powerloss.layout(
            os.environ.get("MDMA_VM_STATE", os.path.join(".run", "vm"))
        )
        handle = self._live_guest()
        marker_dir = os.environ.get(
            "MDMA_POWERLOSS_MARKER_DIR", os.path.join(paths["base"], "markers")
        )
        start_command = os.environ.get(
            "MDMA_POWERLOSS_START_COMMAND",
            "nohup ~/venv/bin/mdma import "
            f"--profile powerloss --json > {paths['results_dir']}/import.log 2>&1 & echo $!",
        )
        return powerloss.run_procedure(
            self.environment,
            handle,
            boundary,
            start_command=start_command,
            import_log=os.path.join(paths["results_dir"], "import.log"),
            source_dir=os.environ.get("MDMA_POWERLOSS_SOURCE", "~/source"),
            target_dir=self.environment.client.mount,
            marker_dir=marker_dir,
            relaunch=lambda: qemu.relaunch(self._guest_name()),
        )

    def test_layout_is_persistent_and_complete(self) -> None:
        paths = powerloss.layout(
            os.environ.get("MDMA_VM_STATE", os.path.join(".run", "vm"))
        )
        powerloss.validate_layout(paths)
        self.assertIn("destination_disk", paths)
        self.assertIn("state_disk", paths)
        self.assertIn("source_dir", paths)

    def test_abrupt_restart_at_publication_boundary(self) -> None:
        results = self._procedure("publication")
        statuses = {s["id"]: s["status"] for s in results["scenarios"]}
        self.assertEqual(statuses["powerloss.guest-live:publication"], "passed")
        self.assertEqual(statuses["powerloss.boundary:publication"], "passed")
        self.assertEqual(statuses["powerloss.abrupt-stop:publication"], "passed")
        # Restart and independent recovery verification are required parts.
        self.assertEqual(statuses["powerloss.restart:publication"], "passed")
        self.assertEqual(statuses["powerloss.recovery:source-unchanged"], "passed")
        self.assertEqual(statuses["powerloss.recovery:no-overwrite"], "passed")
        self.assertEqual(
            statuses["powerloss.recovery:fresh-verification"], "passed"
        )
        # The report scope scenario keeps VM interruption distinct from
        # physical-device power-loss evidence.
        self.assertEqual(statuses["powerloss.report-scope"], "passed")

    def test_abrupt_restart_at_target_receipt_boundary(self) -> None:
        results = self._procedure("target-receipt")
        self.assertEqual(results["status"], "passed", results["scenarios"])

    def test_abrupt_restart_at_local_commit_boundary(self) -> None:
        results = self._procedure("local-commit")
        self.assertEqual(results["status"], "passed", results["scenarios"])


if __name__ == "__main__":
    unittest.main()
