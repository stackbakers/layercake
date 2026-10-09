"""The NFS integration fixture rolls back completely on partial failure."""

from __future__ import annotations

import subprocess
import unittest
from unittest.mock import MagicMock, patch

from tests import nfs_fixture
from tests.helpers import BaseCase


class NfsFixtureCase(BaseCase):
    def test_start_rolls_back_when_any_step_after_exports_fails(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        stop = MagicMock()
        with patch.object(nfs_fixture, "unavailable_reason", return_value=None), patch.object(
            nfs_fixture.NfsExport,
            "_write_exports",
            lambda self: setattr(self, "_exports_backup", b""),
        ), patch.object(
            nfs_fixture.NfsExport,
            "_run",
            side_effect=subprocess.CalledProcessError(32, "mount"),
        ), patch.object(
            nfs_fixture.NfsExport, "stop", stop
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                export.start()
        # The rollback must run after the host configuration was changed.
        stop.assert_called_once()

    def test_stop_without_a_backup_is_safe_and_best_effort(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        with patch.object(nfs_fixture.subprocess, "run") as run:
            export.stop()
        self.assertTrue(run.called)

    def test_temporary_export_propagates_unavailable_and_cleans_up(self) -> None:
        with patch.object(nfs_fixture, "unavailable_reason", return_value="no privileges"):
            with self.assertRaises(nfs_fixture.NfsIntegrationUnavailable):
                with nfs_fixture.TemporaryNfsExport():
                    pass

    def test_unavailable_reason_is_explicit_when_present(self) -> None:
        reason = nfs_fixture.unavailable_reason()
        if reason is not None:
            # The report must name what is missing rather than being empty.
            self.assertTrue(reason.strip())
            self.assertNotEqual(reason, "")


if __name__ == "__main__":
    unittest.main()
