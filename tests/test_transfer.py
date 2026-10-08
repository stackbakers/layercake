"""Verified copies are hashed before and after non-replacing publication."""

from __future__ import annotations

import errno
import hashlib
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from mdma.targets import LocalTargetBackend
from mdma.transfer import (
    VerificationError,
    copy_verified_file,
    verify_existing_candidate,
)
from tests.helpers import BaseCase


class TransferCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.backend = LocalTargetBackend(self.root)

    def source(self, name: str, data: bytes) -> bytes:
        path = os.path.join(self.root.encode(), name.encode())
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as stream:
            stream.write(data)
        return path

    def transfer(self, source: bytes, destination: bytes):
        return copy_verified_file(
            self.backend,
            source,
            destination,
            str(uuid.uuid4()),
            str(uuid.uuid4()),
            buffer_size=31,
        )

    def test_copy_is_fully_hashed_and_final_path_is_verified(self) -> None:
        source = self.source("source.bin", b"verified data" * 100)
        result = self.transfer(source, b"archive/2026/media.bin")
        target = os.path.join(self.root.encode(), b"archive/2026/media.bin")

        self.assertEqual(result.size, 1300)
        self.assertEqual(result.sha256, hashlib.sha256(b"verified data" * 100).hexdigest())
        with open(target, "rb") as stream:
            self.assertEqual(stream.read(), b"verified data" * 100)
        self.assertEqual(os.stat(target).st_mtime_ns, result.source_snapshot.mtime_ns)
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o644)

    def test_existing_destination_is_never_overwritten(self) -> None:
        source = self.source("source.bin", b"new bytes")
        destination = os.path.join(self.root.encode(), b"archive/media.bin")
        os.makedirs(os.path.dirname(destination))
        with open(destination, "wb") as stream:
            stream.write(b"keep existing")

        with self.assertRaises(FileExistsError):
            self.transfer(source, b"archive/media.bin")
        with open(destination, "rb") as stream:
            self.assertEqual(stream.read(), b"keep existing")

    def test_staged_corruption_is_detected_before_publication(self) -> None:
        source = self.source("source.bin", b"original payload")
        original_hash = self.backend.hash

        def corrupt_staged(relative_path: bytes):
            if relative_path.startswith(b".mdma/staging/"):
                path = os.path.join(self.root.encode(), relative_path)
                with open(path, "r+b") as stream:
                    stream.write(b"corrupt payload")
            return original_hash(relative_path)

        with patch.object(self.backend, "hash", side_effect=corrupt_staged):
            with self.assertRaisesRegex(VerificationError, "staged destination"):
                self.transfer(source, b"archive/media.bin")
        self.assertFalse(os.path.exists(os.path.join(self.root, "archive", "media.bin")))

    def test_same_size_same_mtime_final_corruption_is_detected(self) -> None:
        source = self.source("source.bin", b"same size payload")
        original_hash = self.backend.hash

        def corrupt_final(relative_path: bytes):
            if relative_path == b"archive/media.bin":
                path = os.path.join(self.root.encode(), relative_path)
                before = os.stat(path)
                with open(path, "r+b") as stream:
                    stream.write(b"changed content!!")
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            return original_hash(relative_path)

        with patch.object(self.backend, "hash", side_effect=corrupt_final):
            with self.assertRaisesRegex(VerificationError, "published destination"):
                self.transfer(source, b"archive/media.bin")

    def test_concurrent_publishers_do_not_replace_the_winner(self) -> None:
        first = self.source("first.bin", b"first publisher")
        second = self.source("second.bin", b"second publisher")
        barrier = threading.Barrier(2)
        publish = self.backend.publish_no_replace

        def synchronize(staging_path: bytes, destination: bytes) -> None:
            barrier.wait(timeout=3)
            publish(staging_path, destination)

        def run(source_path: bytes):
            return copy_verified_file(
                self.backend,
                source_path,
                b"archive/media.bin",
                str(uuid.uuid4()),
                str(uuid.uuid4()),
            )

        outcomes = []
        with patch.object(self.backend, "publish_no_replace", side_effect=synchronize):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(run, first), pool.submit(run, second)]
                for future in futures:
                    try:
                        outcomes.append(future.result(timeout=10))
                    except FileExistsError:
                        outcomes.append("collision")

        self.assertEqual(sum(item == "collision" for item in outcomes), 1)
        final_path = os.path.join(self.root.encode(), b"archive/media.bin")
        with open(final_path, "rb") as stream:
            self.assertIn(stream.read(), (b"first publisher", b"second publisher"))

    def test_flush_failure_leaves_destination_unconfirmed_and_absent(self) -> None:
        source = self.source("source.bin", b"payload")
        with patch.object(self.backend, "flush", side_effect=OSError("fsync failed")):
            with self.assertRaisesRegex(OSError, "fsync failed"):
                self.transfer(source, b"archive/media.bin")
        self.assertFalse(os.path.exists(os.path.join(self.root, "archive", "media.bin")))

    def test_each_file_and_ancestor_fsync_failure_blocks_publication(self) -> None:
        source = self.source("source.bin", b"payload")
        def injected_flush(fail_at: int):
            calls = 0
            real_fsync = os.fsync
            real_flush = self.backend.flush

            def fail_selected_fsync(fd: int) -> None:
                nonlocal calls
                calls += 1
                if calls == fail_at:
                    raise OSError(f"fsync boundary {fail_at} failed")
                real_fsync(fd)

            def flush_with_injected_failure(staging_path: bytes) -> None:
                with patch("mdma.targets.os.fsync", side_effect=fail_selected_fsync):
                    real_flush(staging_path)

            return flush_with_injected_failure

        for fail_at in range(1, 7):
            destination = f"archive/fsync-{fail_at}.bin".encode()
            with patch.object(
                self.backend, "flush", side_effect=injected_flush(fail_at)
            ):
                with self.assertRaisesRegex(OSError, f"fsync boundary {fail_at} failed"):
                    self.transfer(source, destination)
            self.assertFalse(os.path.exists(os.path.join(self.root, os.fsdecode(destination))))

    def test_full_disk_during_copy_never_publishes(self) -> None:
        source = self.source("source.bin", b"payload")
        with patch(
            "mdma.sourceio.os.write",
            side_effect=OSError(errno.ENOSPC, "disk full"),
        ):
            with self.assertRaises(OSError) as caught:
                self.transfer(source, b"archive/media.bin")
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        self.assertFalse(os.path.exists(os.path.join(self.root, "archive", "media.bin")))

    def test_short_writes_during_copy_are_completed_before_publication(self) -> None:
        source = self.source("source.bin", b"partial writes are retried" * 8)
        real_write = os.write

        def short_write(fd: int, data: bytes) -> int:
            return real_write(fd, data[:4])

        with patch("mdma.sourceio.os.write", side_effect=short_write):
            result = self.transfer(source, b"archive/media.bin")
        self.assertEqual(result.size, len(b"partial writes are retried" * 8))

    def test_identical_existing_destination_is_freshly_verified_without_rewrite(self) -> None:
        source = self.source("source.bin", b"same content")
        destination = os.path.join(self.root.encode(), b"archive/media.bin")
        os.makedirs(os.path.dirname(destination))
        with open(destination, "wb") as stream:
            stream.write(b"same content")
        before = os.stat(destination)

        result = verify_existing_candidate(self.backend, source, b"archive/media.bin")
        after = os.stat(destination)

        self.assertEqual(result.sha256, hashlib.sha256(b"same content").hexdigest())
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_stale_stat_or_index_cannot_hide_changed_existing_bytes(self) -> None:
        source = self.source("source.bin", b"same size payload")
        destination = os.path.join(self.root.encode(), b"archive/media.bin")
        os.makedirs(os.path.dirname(destination))
        with open(destination, "wb") as stream:
            stream.write(b"same size payload")
        before = os.stat(destination)
        with open(destination, "r+b") as stream:
            stream.write(b"changed content!!")
        os.utime(destination, ns=(before.st_atime_ns, before.st_mtime_ns))

        with self.assertRaisesRegex(VerificationError, "does not match"):
            verify_existing_candidate(self.backend, source, b"archive/media.bin")

    def test_existing_candidate_fsync_failure_is_not_skipped(self) -> None:
        source = self.source("source.bin", b"same content")
        destination = os.path.join(self.root, "archive", "media.bin")
        os.makedirs(os.path.dirname(destination))
        with open(destination, "wb") as stream:
            stream.write(b"same content")

        with patch("mdma.targets.os.fsync", side_effect=OSError("target fsync failed")):
            with self.assertRaisesRegex(OSError, "target fsync failed"):
                verify_existing_candidate(self.backend, source, b"archive/media.bin")
