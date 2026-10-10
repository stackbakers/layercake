"""Regression coverage for NFS mount-layer ownership and cleanup failures."""

from __future__ import annotations

import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(WORKSPACE, "scripts"))

from testenv import nfs_scenarios  # noqa: E402

from tests.helpers import BaseCase  # noqa: E402


class MountCleanupCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.environment = SimpleNamespace(
            client=SimpleNamespace(mount="/mnt/archive"),
            server=SimpleNamespace(nfs_host="10.10.0.1", host="127.0.0.1", archive="/srv/archive"),
        )

    @staticmethod
    def completed(command: str, code: int = 0, stdout: str = "", stderr: str = ""):
        return subprocess.CompletedProcess(command, code, stdout, stderr)

    def test_busy_replacement_unmount_does_not_overmount_nfs(self) -> None:
        calls = []

        def command(_environment, value, timeout=30):
            calls.append(value)
            if "-o SOURCE,FSTYPE,OPTIONS" in value:
                return self.completed(value, stdout="10.10.0.1:/srv/archive nfs4 rw,hard\n")
            if "umount -- /mnt/archive" in value:
                return self.completed(value, 32, stderr="target is busy")
            return self.completed(value)

        with patch.object(nfs_scenarios, "_client_command", side_effect=command):
            with self.assertRaisesRegex(nfs_scenarios.ScenarioError, "resource retained"):
                nfs_scenarios.replaced_mount_scenario(
                    self.environment,
                    lambda: self.completed("mdma", 1, stderr="mount rejected"),
                )
        self.assertFalse(any("mount -t nfs4" in call for call in calls))
        self.assertTrue(any("mount -t tmpfs" in call for call in calls))

    def test_busy_soft_mount_unmount_is_reported_as_retained(self) -> None:
        calls = []

        def command(_environment, value, timeout=30):
            calls.append(value)
            if "mount -t nfs4" in value:
                return self.completed(value)
            if "umount -- /mnt/archive-soft" in value:
                return self.completed(value, 32, stderr="target is busy")
            return self.completed(value)

        with patch.object(nfs_scenarios, "_client_command", side_effect=command):
            with self.assertRaisesRegex(nfs_scenarios.ScenarioError, "resource retained"):
                nfs_scenarios.soft_mount_rejected_scenario(
                    self.environment,
                    lambda _mount: self.completed("mdma", 1, stderr="soft mount rejected"),
                )
        self.assertEqual(sum("mount -t nfs4" in call for call in calls), 1)

