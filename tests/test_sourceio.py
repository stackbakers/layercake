"""Full-content source snapshots and bounded copy verification."""

from __future__ import annotations

import hashlib
import os
from unittest.mock import patch

from mdma.sourceio import (
    SourceChangedError,
    copy_source_and_hash,
    hash_source,
    iterate_source_chunks,
)
from tests.helpers import BaseCase


class SourceIoCase(BaseCase):
    def test_iterate_source_chunks_streams_stable_content(self) -> None:
        source = self.path("source.bin")
        payload = bytes(range(251)) * 40
        with open(source, "wb") as stream:
            stream.write(payload)
        snapshot = hash_source(source)
        chunks = list(iterate_source_chunks(source, snapshot, buffer_size=97))
        self.assertTrue(all(len(chunk) <= 97 for chunk in chunks))
        self.assertEqual(b"".join(chunks), payload)

    def test_iterate_source_chunks_rejects_a_replaced_file(self) -> None:
        source = self.path("source.bin")
        with open(source, "wb") as stream:
            stream.write(b"identical bytes")
        snapshot = hash_source(source)
        replacement = self.path("replacement.bin")
        with open(replacement, "wb") as stream:
            stream.write(b"identical bytes")
        os.utime(replacement, ns=(snapshot.mtime_ns, snapshot.mtime_ns))
        os.replace(replacement, source)
        with self.assertRaises(SourceChangedError):
            list(iterate_source_chunks(source, snapshot))

    def test_iterate_source_chunks_does_not_follow_a_symlink(self) -> None:
        target = self.path("real.bin")
        with open(target, "wb") as stream:
            stream.write(b"payload")
        snapshot = hash_source(target)
        link = self.path("link.bin")
        os.symlink(target, link)
        with self.assertRaises(OSError) as caught:
            list(iterate_source_chunks(link, snapshot))
        self.assertNotIsInstance(caught.exception, SourceChangedError)

    def test_iterate_source_chunks_validates_the_buffer_size(self) -> None:
        with self.assertRaises(ValueError):
            list(iterate_source_chunks(self.path("missing.bin"), None, buffer_size=0))
    def test_snapshot_and_copy_rehash_complete_content(self) -> None:
        source = self.path("source.bin")
        payload = bytes(range(251)) * 100
        with open(source, "wb") as stream:
            stream.write(payload)
        snapshot = hash_source(source, buffer_size=97)
        staging = self.path("staging.bin")
        fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            digest, byte_count = copy_source_and_hash(source, fd, snapshot, buffer_size=83)
        finally:
            os.close(fd)

        with open(staging, "rb") as stream:
            copied = stream.read()
        self.assertEqual(copied, payload)
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertEqual(byte_count, len(payload))

    def test_changed_source_is_not_copied_as_verified(self) -> None:
        source = self.path("source.bin")
        with open(source, "wb") as stream:
            stream.write(b"before")
        snapshot = hash_source(source)
        with open(source, "wb") as stream:
            stream.write(b"after!")
        staging = self.path("staging.bin")
        fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with self.assertRaises(SourceChangedError):
                copy_source_and_hash(source, fd, snapshot)
        finally:
            os.close(fd)

    def test_source_change_during_initial_hash_is_detected(self) -> None:
        source = self.path("source.bin")
        with open(source, "wb") as stream:
            stream.write(b"a" * 4096)
        real_read = os.read
        changed = False

        def read_and_mutate(fd: int, count: int) -> bytes:
            nonlocal changed
            block = real_read(fd, count)
            if block and not changed:
                changed = True
                with open(source, "r+b") as stream:
                    stream.seek(0)
                    stream.write(b"z")
            return block

        with patch("mdma.sourceio.os.read", side_effect=read_and_mutate):
            with self.assertRaises(SourceChangedError):
                hash_source(source, buffer_size=512)

    def test_short_reads_and_short_writes_are_retried(self) -> None:
        source = self.path("source.bin")
        payload = b"0123456789" * 100
        with open(source, "wb") as stream:
            stream.write(payload)
        snapshot = hash_source(source, buffer_size=31)
        staging = self.path("staging.bin")
        destination_fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        real_read = os.read
        real_write = os.write

        def short_read(fd: int, count: int) -> bytes:
            return real_read(fd, min(count, 7))

        def short_write(fd: int, block: bytes) -> int:
            return real_write(fd, block[:5])

        try:
            with (
                patch("mdma.sourceio.os.read", side_effect=short_read),
                patch("mdma.sourceio.os.write", side_effect=short_write),
            ):
                copy_source_and_hash(source, destination_fd, snapshot, buffer_size=41)
        finally:
            os.close(destination_fd)
        with open(staging, "rb") as stream:
            self.assertEqual(stream.read(), payload)

    def test_large_file_reads_are_bounded_by_buffer_size(self) -> None:
        source = self.path("large.bin")
        with open(source, "wb") as stream:
            stream.write(b"x" * (3 * 1024 * 1024))
        real_read = os.read
        requests: list[int] = []

        def observed_read(fd: int, count: int) -> bytes:
            requests.append(count)
            return real_read(fd, count)

        with patch("mdma.sourceio.os.read", side_effect=observed_read):
            snapshot = hash_source(source, buffer_size=64 * 1024)

        self.assertEqual(snapshot.size, 3 * 1024 * 1024)
        self.assertTrue(requests)
        self.assertLessEqual(max(requests), 64 * 1024)
