"""Bounded source hashing and mutation-detecting copy streams."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

DEFAULT_BUFFER_SIZE = 8 * 1024 * 1024


class SourceChangedError(OSError):
    """Source content or observable attributes changed during transfer."""


_source_guard = ContextVar("mdma_source_guard", default=None)


def check_source_guard() -> None:
    guard = _source_guard.get()
    if guard is not None:
        guard()


@contextmanager
def guarded_source(guard):
    token = _source_guard.set(guard)
    try:
        check_source_guard()
        yield
    finally:
        _source_guard.reset(token)


@dataclass(frozen=True)
class SourceSnapshot:
    device: int
    inode: int
    mode: int
    size: int
    mtime_ns: int
    ctime_ns: int
    sha256: str

    @classmethod
    def from_stat(cls, st: os.stat_result, sha256: str) -> SourceSnapshot:
        return cls(
            device=st.st_dev,
            inode=st.st_ino,
            mode=stat.S_IMODE(st.st_mode),
            size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            ctime_ns=st.st_ctime_ns,
            sha256=sha256,
        )

    def matches_stat(self, st: os.stat_result) -> bool:
        return (
            stat.S_ISREG(st.st_mode)
            and st.st_dev == self.device
            and st.st_ino == self.inode
            and stat.S_IMODE(st.st_mode) == self.mode
            and st.st_size == self.size
            and st.st_mtime_ns == self.mtime_ns
            and st.st_ctime_ns == self.ctime_ns
        )


def _open_source(path: str | bytes) -> int:
    check_source_guard()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("source is not a regular file")
    return fd


def _check_source_snapshot(path: str | bytes, fd: int, snapshot: SourceSnapshot) -> None:
    check_source_guard()
    if not snapshot.matches_stat(os.fstat(fd)):
        raise SourceChangedError("source attributes changed during hashing or copying")
    try:
        path_stat = os.stat(path, follow_symlinks=False)
    except OSError as exc:
        raise SourceChangedError(f"source path changed or became unreadable: {exc}") from exc
    if not snapshot.matches_stat(path_stat):
        raise SourceChangedError("source path no longer names the initially hashed file")


def hash_source(
    path: str | bytes, buffer_size: int = DEFAULT_BUFFER_SIZE
) -> SourceSnapshot:
    """Read and cross-check complete source hashes with bounded memory."""
    if buffer_size < 1:
        raise ValueError("buffer_size must be positive")
    fd = _open_source(path)
    try:
        before = os.fstat(fd)
        digest = hashlib.sha256()
        while True:
            block = os.read(fd, buffer_size)
            if not block:
                break
            digest.update(block)
        after = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or (
            before.st_dev,
            before.st_ino,
            stat.S_IMODE(before.st_mode),
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
        ) != (
            after.st_dev,
            after.st_ino,
            stat.S_IMODE(after.st_mode),
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            raise SourceChangedError("source changed while its initial hash was read")
        snapshot = SourceSnapshot.from_stat(before, digest.hexdigest())
        _check_source_snapshot(path, fd, snapshot)

        # Filesystems with coarse timestamp resolution can report unchanged
        # attributes for a same-size rewrite. A second full read detects a
        # stable byte change that happened while the first digest was built.
        os.lseek(fd, 0, os.SEEK_SET)
        confirmation = hashlib.sha256()
        confirmation_size = 0
        while True:
            block = os.read(fd, buffer_size)
            if not block:
                break
            confirmation.update(block)
            confirmation_size += len(block)
        _check_source_snapshot(path, fd, snapshot)
        if confirmation_size != snapshot.size or confirmation.hexdigest() != snapshot.sha256:
            raise SourceChangedError("source bytes changed while its initial hash was read")
        return snapshot
    finally:
        os.close(fd)


def _write_all(fd: int, block: bytes) -> None:
    view = memoryview(block)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError("short write while copying source")
        view = view[written:]


def copy_source_and_hash(
    path: str | bytes,
    destination_fd: int,
    expected: SourceSnapshot,
    buffer_size: int = DEFAULT_BUFFER_SIZE,
) -> tuple[str, int]:
    """Copy a stable source to an open staging file while hashing its stream."""
    if buffer_size < 1:
        raise ValueError("buffer_size must be positive")
    digest = hashlib.sha256()
    byte_count = 0
    for block in iterate_source_chunks(path, expected, buffer_size):
        digest.update(block)
        byte_count += len(block)
        _write_all(destination_fd, block)
    actual_digest = digest.hexdigest()
    if byte_count != expected.size or actual_digest != expected.sha256:
        raise SourceChangedError("source bytes differ from the initial full-file hash")
    return actual_digest, byte_count


def iterate_source_chunks(
    path: str | bytes,
    expected: SourceSnapshot,
    buffer_size: int = DEFAULT_BUFFER_SIZE,
) -> Iterator[bytes]:
    """Yield the bytes of a stable source with bounded memory.

    The shared source-safety checks apply to every consumer, including remote
    transfers: the path is opened without following a symlink, must be a
    regular file, and its complete snapshot (device, inode, mode, size,
    modification and change time, path identity) is re-checked before and
    after the stream. Any observable change raises :class:`SourceChangedError`
    instead of silently transferring different files.
    """
    if buffer_size < 1:
        raise ValueError("buffer_size must be positive")
    source_fd = _open_source(path)
    try:
        _check_source_snapshot(path, source_fd, expected)
        while True:
            block = os.read(source_fd, buffer_size)
            if not block:
                break
            yield block
        _check_source_snapshot(path, source_fd, expected)
    finally:
        os.close(source_fd)
