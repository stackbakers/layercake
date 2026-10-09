"""Cross-process advisory claims for source media roots."""

from __future__ import annotations

import fcntl
import hashlib
import os
import stat


class SourceBusyError(Exception):
    """Another mdma process currently owns this source."""


def _claim_directory() -> bytes:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    parent = os.fsencode(runtime) if runtime else os.fsencode(f"/tmp/mdma-{os.getuid()}")
    if not runtime:
        try:
            os.mkdir(parent, 0o700)
        except FileExistsError:
            pass
    try:
        st = os.stat(parent, follow_symlinks=False)
    except OSError as exc:
        raise OSError(f"runtime directory cannot be inspected: {exc}") from exc
    if (
        not stat.S_ISDIR(st.st_mode)
        or stat.S_ISLNK(st.st_mode)
        or st.st_uid != os.getuid()
        or stat.S_IMODE(st.st_mode) & 0o077
    ):
        raise OSError("runtime directory must be a private directory owned by this user")

    claim_dir = os.path.join(parent, b"mdma", b"source-claims")
    current = parent
    for component in (b"mdma", b"source-claims"):
        current = os.path.join(current, component)
        try:
            os.mkdir(current, 0o700)
        except FileExistsError:
            pass
        child = os.stat(current, follow_symlinks=False)
        if (
            not stat.S_ISDIR(child.st_mode)
            or stat.S_ISLNK(child.st_mode)
            or child.st_uid != os.getuid()
            or stat.S_IMODE(child.st_mode) & 0o077
        ):
            raise OSError("source-claim directory is not private and user-owned")
    return claim_dir


def source_claim_key(source_root: str | bytes) -> str:
    """Derive a stable claim key from canonical path and mounted-device identity."""
    root = os.path.realpath(os.fsencode(source_root))
    try:
        root_stat = os.stat(root, follow_symlinks=False)
    except OSError as exc:
        raise OSError(f"source root cannot be inspected for claim: {exc}") from exc
    if not stat.S_ISDIR(root_stat.st_mode):
        raise OSError("source claim requires a directory root")
    identity = b"mdma-source-claim-v1\0" + root + b"\0" + str(root_stat.st_dev).encode()
    return hashlib.sha256(identity).hexdigest()


class SourceClaim:
    """One exclusive advisory claim held until the context is exited."""

    def __init__(self, source_root: str | bytes) -> None:
        self.source_root = os.fsencode(source_root)
        self.key = source_claim_key(self.source_root)
        self._fd: int | None = None

    def acquire(self) -> SourceClaim:
        if self._fd is not None:
            raise RuntimeError("source claim is already acquired")
        path = os.path.join(_claim_directory(), self.key.encode("ascii") + b".lock")
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            entry = os.fstat(fd)
            if not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.getuid():
                raise OSError("source-claim lock is not a regular user-owned file")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SourceBusyError(
                    "source is already claimed by another mdma process: "
                    f"{os.fsdecode(self.source_root)}"
                ) from exc
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return self

    def release(self) -> None:
        if self._fd is not None:
            fd, self._fd = self._fd, None
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def detach(self) -> None:
        """Hand the claim to an inherited worker without releasing the lock.

        The lock lives on the open file description; a forked worker inherits
        it. Closing this process's descriptor (without ``LOCK_UN``) leaves the
        worker as the only holder, so a supervisor that cannot confirm the
        worker stopped keeps the medium claimed instead of freeing it.
        """
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)

    def __enter__(self) -> SourceClaim:
        return self.acquire()

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.release()


def claim_source(source_root: str | bytes) -> SourceClaim:
    """Return a claim context; the lock is acquired on ``with`` entry."""
    return SourceClaim(source_root)
