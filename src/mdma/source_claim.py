"""Cross-process advisory claims for source media roots."""

from __future__ import annotations

import fcntl
import hashlib
import os
import stat
from contextlib import contextmanager
from contextvars import ContextVar

_active_claims = ContextVar("mdma_active_source_claims", default=())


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
    """Claim the filesystem, including bind aliases and subdirectory sources.

    Deliberately conservative: independent trees on one filesystem serialize.
    UUIDs and mount IDs cannot be used here: copied UUIDs may be simultaneous,
    and bind mounts of the same filesystem have different mount IDs.
    """
    root = os.path.realpath(os.fsencode(source_root))
    try:
        root_stat = os.stat(root, follow_symlinks=False)
    except OSError as exc:
        raise OSError(f"source root cannot be inspected for claim: {exc}") from exc
    if not stat.S_ISDIR(root_stat.st_mode):
        raise OSError("source claim requires a directory root")
    return device_claim_key(root_stat.st_dev)


def device_claim_key(device_number: int) -> str:
    identity = b"mdma-source-claim-v2\0" + str(device_number).encode()
    return hashlib.sha256(identity).hexdigest()


class SourceClaim:
    """One exclusive advisory claim held until the context is exited."""

    def __init__(self, source_root: str | bytes, *, device_number: int | None = None) -> None:
        self.source_root = os.fsencode(source_root)
        self.key = (
            source_claim_key(self.source_root)
            if device_number is None
            else device_claim_key(device_number)
        )
        self._fd: int | None = None
        self._context_token = None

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
        self.acquire()
        self._context_token = _active_claims.set((*_active_claims.get(), self))
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        try:
            self.release()
        finally:
            if self._context_token is not None:
                _active_claims.reset(self._context_token)
                self._context_token = None


def claim_source(source_root: str | bytes) -> SourceClaim:
    """Return a claim context; the lock is acquired on ``with`` entry."""
    return SourceClaim(source_root)


def claim_device(device_number: int) -> SourceClaim:
    """Acquire the same lock as a mounted path, including for an unmounted block."""
    return SourceClaim(
        f"device {os.major(device_number)}:{os.minor(device_number)}", device_number=device_number
    )


@contextmanager
def source_claim_scope(source_root: str | bytes, *, device_number: int | None = None):
    """Core entrypoints reuse an enclosing CLI claim or acquire their own.

    Explicit claim_source calls remain exclusive, even in the same process.
    """
    key = (
        source_claim_key(source_root) if device_number is None else device_claim_key(device_number)
    )
    for claim in _active_claims.get():
        if claim.key == key and claim._fd is not None:
            yield claim
            return
    pending = claim_source(source_root) if device_number is None else claim_device(device_number)
    with pending as claim:
        yield claim
