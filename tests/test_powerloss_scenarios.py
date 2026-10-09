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
            name=f"powerloss-{self.environment.client.host}",
            qmp_socket=os.path.join(paths["marker_dir"], "powerloss.qmp"),
            disks=[paths["destination_disk"], paths["state_disk"]],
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

        record = self._guest_record()
        results = powerloss.run_procedure(self.environment, record, "publication")
        statuses = {s["id"]: s["status"] for s in results["scenarios"]}
        self.assertEqual(statuses["powerloss.boundary:publication"], "passed")
        self.assertEqual(statuses["powerloss.abrupt-stop:publication"], "passed")
        # The report scope scenario keeps VM interruption distinct from
        # physical-device power-loss evidence.
        self.assertEqual(statuses["powerloss.report-scope"], "passed")

    def test_abrupt_restart_at_target_receipt_boundary(self) -> None:

        record = self._guest_record()
        results = powerloss.run_procedure(self.environment, record, "target-receipt")
        self.assertTrue(
            all(s["status"] == "passed" for s in results["scenarios"])
        )

    def test_abrupt_restart_at_local_commit_boundary(self) -> None:

        record = self._guest_record()
        results = powerloss.run_procedure(self.environment, record, "local-commit")
        self.assertTrue(
            all(s["status"] == "passed" for s in results["scenarios"])
        )


if __name__ == "__main__":
    unittest.main()
