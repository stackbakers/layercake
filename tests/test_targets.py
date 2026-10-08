"""Local target validation and backend contract checks."""

from __future__ import annotations

import errno
import os
import uuid
from unittest.mock import patch

from mdma.targets import (
    LocalTargetBackend,
    TargetCapabilities,
    TargetError,
    require_durable_capabilities,
)
from tests.helpers import BaseCase


class LocalTargetCase(BaseCase):
    def test_validate_reports_local_filesystem_and_unprobed_write_capabilities(self) -> None:
        with patch("mdma.targets.filesystem_type", return_value="ext4"):
            capabilities = LocalTargetBackend(self.root).validate()

        self.assertEqual(capabilities.filesystem_type, "ext4")
        self.assertGreaterEqual(capabilities.device, 0)
        self.assertIsNone(capabilities.hardlinks)
        self.assertIsNone(capabilities.file_fsync)
        self.assertIsNone(capabilities.directory_fsync)

    def test_network_filesystem_is_rejected(self) -> None:
        with patch("mdma.targets.filesystem_type", return_value="nfs4"):
            with self.assertRaisesRegex(TargetError, "network-mounted"):
                LocalTargetBackend(self.root).validate()

    def test_sshfs_mount_is_rejected(self) -> None:
        with patch("mdma.targets.filesystem_type", return_value="fuse.sshfs"):
            with self.assertRaisesRegex(TargetError, "network-mounted"):
                LocalTargetBackend(self.root).validate()

    def test_symlinked_target_root_is_rejected(self) -> None:
        real = self.path("real")
        os.mkdir(real)
        link = self.path("link")
        os.symlink(real, link)
        with patch("mdma.targets.filesystem_type", return_value="ext4"):
            with self.assertRaisesRegex(TargetError, "symlink"):
                LocalTargetBackend(link).validate()

    def test_non_directory_target_is_rejected(self) -> None:
        target = self.path("file")
        with open(target, "wb") as stream:
            stream.write(b"")
        with patch("mdma.targets.filesystem_type", return_value="ext4"):
            with self.assertRaisesRegex(TargetError, "not a directory"):
                LocalTargetBackend(target).validate()

    def test_relative_target_is_rejected(self) -> None:
        with self.assertRaisesRegex(TargetError, "absolute"):
            LocalTargetBackend(b"relative").validate()

    def test_missing_target_is_rejected(self) -> None:
        with patch("mdma.targets.filesystem_type", return_value="ext4"):
            with self.assertRaisesRegex(TargetError, "cannot be inspected"):
                LocalTargetBackend(os.path.join(self.root, "missing")).validate()

    def test_unsupported_or_unprobed_durability_is_rejected(self) -> None:
        capabilities = TargetCapabilities("ext4", 1, True, False, None)
        with self.assertRaisesRegex(TargetError, "file_fsync, directory_fsync"):
            require_durable_capabilities(capabilities)

    def test_all_durability_capabilities_are_required(self) -> None:
        capabilities = TargetCapabilities("ext4", 1, True, True, True)
        require_durable_capabilities(capabilities)

    def test_staging_is_exclusive_and_synced(self) -> None:
        backend = LocalTargetBackend(self.root)
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        staging = backend.create_staging(job_id, attempt_id)
        with open(staging, "rb") as stream:
            self.assertEqual(stream.read(), b"")
        with self.assertRaises(FileExistsError):
            backend.create_staging(job_id, attempt_id)

        offset = 0
        while offset < len(b"verified payload"):
            offset += backend.write(staging, b"verified payload"[offset:])
        backend.flush(staging)
        with open(staging, "rb") as stream:
            self.assertEqual(stream.read(), b"verified payload")
        backend.release_staging(staging)

    def test_short_staging_writes_are_reported_for_retry(self) -> None:
        backend = LocalTargetBackend(self.root)
        staging = backend.create_staging(str(uuid.uuid4()), str(uuid.uuid4()))
        real_write = os.write

        def short_write(fd: int, data: bytes) -> int:
            return real_write(fd, data[:3])

        with patch("mdma.targets.os.write", side_effect=short_write):
            self.assertEqual(backend.write(staging, b"abcdefgh"), 3)
        with open(staging, "rb") as stream:
            self.assertEqual(stream.read(), b"abc")
        backend.release_staging(staging)

    def test_full_disk_write_error_is_explicit(self) -> None:
        backend = LocalTargetBackend(self.root)
        staging = backend.create_staging(str(uuid.uuid4()), str(uuid.uuid4()))
        with patch("mdma.targets.os.write", side_effect=OSError(errno.ENOSPC, "disk full")):
            with self.assertRaises(OSError) as caught:
                backend.write(staging, b"payload")
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        backend.release_staging(staging)

    def test_file_or_ancestor_fsync_failure_is_explicit(self) -> None:
        backend = LocalTargetBackend(self.root)
        staging = backend.create_staging(str(uuid.uuid4()), str(uuid.uuid4()))
        backend.write(staging, b"payload")

        calls = 0

        def fail_second_fsync(_fd: int) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("ancestor fsync failed")

        with patch("mdma.targets.os.fsync", side_effect=fail_second_fsync):
            with self.assertRaisesRegex(OSError, "ancestor fsync failed"):
                backend.flush(staging)
        self.assertGreaterEqual(calls, 2)
        backend.release_staging(staging)

    def test_cleanup_refuses_active_attempt_then_removes_owned_files(self) -> None:
        backend = LocalTargetBackend(self.root)
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        staging = backend.create_staging(job_id, attempt_id)
        with self.assertRaisesRegex(TargetError, "still active"):
            backend.cleanup_owned_staging(job_id, attempt_id)
        self.assertTrue(os.path.exists(staging))

        backend.release_staging(staging)
        backend.cleanup_owned_staging(job_id, attempt_id)
        self.assertFalse(os.path.exists(os.path.dirname(staging)))

    def test_unrecognized_staging_entry_is_left_untouched(self) -> None:
        backend = LocalTargetBackend(self.root)
        job_id = str(uuid.uuid4())
        job_directory = os.path.join(
            self.root, ".mdma", "staging", job_id
        )
        os.makedirs(job_directory)
        unknown = os.path.join(job_directory, "unknown")
        with open(unknown, "wb") as stream:
            stream.write(b"keep")

        issues = backend.cleanup_job_staging(job_id)
        self.assertEqual(len(issues), 1)
        with open(unknown, "rb") as stream:
            self.assertEqual(stream.read(), b"keep")

    def test_symlink_inside_attempt_is_never_removed(self) -> None:
        backend = LocalTargetBackend(self.root)
        job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        staging = backend.create_staging(job_id, attempt_id)
        backend.release_staging(staging)
        with open(os.path.join(self.root, "outside"), "wb") as stream:
            stream.write(b"outside")
        os.unlink(staging)
        os.symlink(os.path.join(self.root, "outside"), staging)

        with self.assertRaisesRegex(TargetError, "non-regular entry"):
            backend.cleanup_owned_staging(job_id, attempt_id)
        self.assertTrue(os.path.islink(staging))
        with open(os.path.join(self.root, "outside"), "rb") as stream:
            self.assertEqual(stream.read(), b"outside")
