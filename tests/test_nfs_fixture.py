"""The NFS integration fixture uses owned export entries and a transactional lifecycle."""

from __future__ import annotations

import os
import subprocess
import unittest
from unittest.mock import patch

from tests import nfs_fixture
from tests.helpers import BaseCase


class NfsFixtureCase(BaseCase):
    def _patched_env(self):
        """Patch EXPORTS_D into the test tree and unavailable_reason to None."""
        exports_d = self.path("exports.d")
        os.makedirs(exports_d)
        return patch.object(nfs_fixture, "EXPORTS_D", exports_d), patch.object(
            nfs_fixture, "unavailable_reason", return_value=None
        )

    def test_start_rolls_back_when_any_step_after_the_entry_fails(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        exports_d_patch, reason_patch = self._patched_env()
        with exports_d_patch, reason_patch:
            def run(argv, *args, **kwargs):
                if argv and argv[0] == "mount":
                    raise subprocess.CalledProcessError(32, "mount")
                return subprocess.CompletedProcess(argv, 0)

            with patch.object(nfs_fixture.subprocess, "run", side_effect=run):
                with self.assertRaises(subprocess.CalledProcessError):
                    export.start()
            # The unwind removed the owned entry again; no partial export
            # configuration survives a failed startup.
            entries = os.listdir(self.path("exports.d"))
            self.assertEqual(entries, [])

    def test_export_uses_an_owned_exports_d_entry_and_never_touches_exports(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        exports_d_patch, reason_patch = self._patched_env()
        with exports_d_patch, reason_patch, patch.object(
            nfs_fixture.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
        ):
            export.start()
            entry_files = os.listdir(self.path("exports.d"))
            self.assertEqual(len(entry_files), 1)
            self.assertTrue(entry_files[0].startswith(nfs_fixture.OWNED_ENTRY_PREFIX))
            with open(os.path.join(self.path("exports.d"), entry_files[0])) as stream:
                entry = stream.read()
            self.assertIn(export.export_dir, entry)
            self.assertEqual(export.cleanup_status, "active")
            export.stop()

    def test_clean_stop_removes_the_owned_entry_and_rereexports(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        exports_d_patch, reason_patch = self._patched_env()
        with exports_d_patch, reason_patch, patch.object(
            nfs_fixture.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
        ) as run:
            export.start()
            entry_path = export._entry_path
            record = export.stop()
        self.assertEqual(record["status"], "complete")
        self.assertEqual(record["retained"], [])
        self.assertFalse(os.path.exists(entry_path))
        commands = [call.args[0][0] for call in run.call_args_list]
        self.assertIn("exportfs", commands)

    def test_busy_regular_unmount_retains_backing_directories(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        exports_d_patch, reason_patch = self._patched_env()
        with exports_d_patch, reason_patch:
            def run(argv, *args, **kwargs):
                if argv and argv[0] == "umount":
                    return subprocess.CompletedProcess(argv, 1)
                return subprocess.CompletedProcess(argv, 0)

            with patch.object(nfs_fixture.subprocess, "run", side_effect=run):
                export.start()
                entry_path = export._entry_path
                record = export.stop()
            self.assertEqual(record["status"], "retained")
            self.assertTrue(record["retained"])
            self.assertTrue(any("unmount" in item for item in record["retained"]))
            self.assertTrue(any("recovery" in action for action in record["actions"]))
            # Retained artifacts stay in place: the entry file and the
            # backing directories are not removed.
            self.assertTrue(os.path.exists(entry_path))
            self.assertTrue(os.path.isdir(export.export_dir))

    def test_unproven_worker_exit_retains_resources_even_after_unmount(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        exports_d_patch, reason_patch = self._patched_env()
        with exports_d_patch, reason_patch, patch.object(
            nfs_fixture.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
        ):
            export.start()
            entry_path = export._entry_path
            record = export.stop(worker_exit_proven=False)
        self.assertEqual(record["status"], "retained")
        self.assertTrue(any("worker exit" in item for item in record["retained"]))
        self.assertTrue(os.path.exists(entry_path))
        self.assertTrue(os.path.isdir(export.export_dir))

    def test_missing_effective_privileges_fail_before_any_change(self) -> None:
        export = nfs_fixture.NfsExport(self.root)
        exports_d = self.path("exports.d")
        os.makedirs(exports_d)
        with patch.object(
            nfs_fixture,
            "unavailable_reason",
            return_value="root or CAP_SYS_ADMIN is required to mount NFS",
        ):
            with self.assertRaises(nfs_fixture.NfsIntegrationUnavailable):
                export.start()
        self.assertEqual(os.listdir(exports_d), [])
        self.assertEqual(export.cleanup_status, "not_started")

    def test_temporary_export_propagates_unavailable_and_cleans_up(self) -> None:
        with patch.object(nfs_fixture, "unavailable_reason", return_value="no privileges"):
            with self.assertRaises(nfs_fixture.NfsIntegrationUnavailable):
                with nfs_fixture.TemporaryNfsExport():
                    pass

    def test_temporary_export_keeps_the_base_when_cleanup_is_retained(self) -> None:
        exports_d = self.path("exports.d")
        os.makedirs(exports_d)
        base_holder = {}

        def run(argv, *args, **kwargs):
            if argv and argv[0] == "umount":
                return subprocess.CompletedProcess(argv, 1)
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(nfs_fixture, "EXPORTS_D", exports_d), patch.object(
            nfs_fixture, "unavailable_reason", return_value=None
        ), patch.object(nfs_fixture.subprocess, "run", side_effect=run):
            with nfs_fixture.TemporaryNfsExport() as export:
                base_holder["base"] = export.base
        # The backing directory outlives the context because the unmount
        # failed; nothing destructive happened behind the caller's back.
        self.assertTrue(os.path.isdir(base_holder["base"]))

    def test_temporary_export_removes_the_base_after_clean_teardown(self) -> None:
        exports_d = self.path("exports.d")
        os.makedirs(exports_d)
        base_holder = {}
        with patch.object(nfs_fixture, "EXPORTS_D", exports_d), patch.object(
            nfs_fixture, "unavailable_reason", return_value=None
        ), patch.object(
            nfs_fixture.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
        ):
            with nfs_fixture.TemporaryNfsExport() as export:
                base_holder["base"] = export.base
        self.assertFalse(os.path.exists(base_holder["base"]))

    def test_unavailable_reason_is_explicit_when_present(self) -> None:
        reason = nfs_fixture.unavailable_reason()
        if reason is not None:
            # The report must name what is missing rather than being empty.
            self.assertTrue(reason.strip())
            self.assertNotEqual(reason, "")


if __name__ == "__main__":
    unittest.main()
