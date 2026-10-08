"""Initialization, owned capability probes and read-only doctor."""

from __future__ import annotations

import json
import os
from unittest.mock import patch

from mdma.local_target import (
    _fsync_directory,
    diagnose_local_target,
    initialize_local_target,
)
from tests.helpers import BaseCase


class LocalTargetLifecycleCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.filesystem_patch = patch("mdma.targets.filesystem_type", return_value="ext4")
        self.filesystem_patch.start()
        self.addCleanup(self.filesystem_patch.stop)

    def _snapshot(self) -> dict[str, tuple[bytes, int]]:
        snapshot = {}
        for directory, _subdirs, names in os.walk(self.root):
            for name in names:
                path = os.path.join(directory, name)
                with open(path, "rb") as stream:
                    data = stream.read()
                snapshot[os.path.relpath(path, self.root)] = (data, os.stat(path).st_mtime_ns)
        return snapshot

    def test_initialization_creates_identity_and_preserves_uuid(self) -> None:
        first = initialize_local_target(self.root)
        second = initialize_local_target(self.root)

        self.assertTrue(first.initialized)
        self.assertIsNotNone(first.target_uuid)
        self.assertEqual(second.target_uuid, first.target_uuid)
        self.assertTrue(first.hardlinks)
        self.assertTrue(first.file_fsync)
        self.assertTrue(first.directory_fsync)

    def test_doctor_is_read_only(self) -> None:
        initialize_local_target(self.root)
        before = self._snapshot()
        diagnosis = diagnose_local_target(self.root)
        after = self._snapshot()

        self.assertTrue(diagnosis.initialized)
        self.assertEqual(before, after)

    def test_doctor_does_not_initialize_an_empty_target(self) -> None:
        before = self._snapshot()
        diagnosis = diagnose_local_target(self.root)
        after = self._snapshot()

        self.assertFalse(diagnosis.initialized)
        self.assertEqual(before, after)

    def test_hardlink_failure_prevents_identity_creation(self) -> None:
        with patch("mdma.local_target.os.link", side_effect=OSError("hardlinks unsupported")):
            with self.assertRaisesRegex(OSError, "hardlinks unsupported"):
                initialize_local_target(self.root)

        self.assertFalse(os.path.exists(os.path.join(self.root, ".mdma", "target.json")))
        self.assertFalse(any(name.startswith(b".probe-") for name in os.listdir(
            os.path.join(self.root, ".mdma", "staging")
        )))

    def test_fsync_failure_prevents_identity_creation(self) -> None:
        with patch("mdma.local_target.os.fsync", side_effect=OSError("fsync unsupported")):
            with self.assertRaisesRegex(OSError, "fsync unsupported"):
                initialize_local_target(self.root)

        self.assertFalse(os.path.exists(os.path.join(self.root, ".mdma", "target.json")))

    def test_initialization_syncs_target_root_and_fails_if_it_cannot(self) -> None:
        sync_directory = _fsync_directory
        synced: list[bytes] = []

        def fail_target_root(path: bytes) -> None:
            synced.append(path)
            if path == os.fsencode(self.root):
                raise OSError("target root fsync failed")
            sync_directory(path)

        with patch("mdma.local_target._fsync_directory", side_effect=fail_target_root):
            with self.assertRaisesRegex(OSError, "target root fsync failed"):
                initialize_local_target(self.root)

        self.assertIn(os.fsencode(self.root), synced)

    def test_cli_init_target_and_doctor_json(self) -> None:
        code, out, err = self.run_cli("init-target", self.root, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["schema"], "mdma.target-diagnosis")

        code, out, err = self.run_cli("doctor", self.root, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(json.loads(out)["initialized"])
