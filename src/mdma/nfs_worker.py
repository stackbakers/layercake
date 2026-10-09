"""Supervised worker processes for blocking NFS I/O.

A hard NFS mount can block a thread indefinitely inside the kernel. Every
potentially blocking NFS syscall is therefore executed in a forked worker
process that inherits the pinned mount descriptors and the controller's source
claim (an inherited ``flock`` keeps the medium claimed even if the controller
unwinds). This includes opening the mount root, opening relative paths,
reading, writing, file ``fsync`` and directory-chain ``fsync`` — the
controller itself never issues an NFS syscall.

Workers stream bounded progress frames to the controller, so a healthy long
operation is never cancelled for lacking byte progress, while a real stall is
reported as a *pending* cancellation rather than as a confirmed stop. The
controller never invents a kill success: when a cancellation or timeout occurs
and the worker cannot be shown to have exited, the operation is not confirmed,
the worker keeps its handles (and the retained source claim) and the caller is
told that termination is still pending.

Every relative open re-checks the opened descriptor's filesystem device against
the pinned mount, so a nested mount below the archive (for example one mounted
over ``.mdma/staging``) is rejected instead of receiving writes that belong to
the bound archive.
"""

from __future__ import annotations

import array
import base64
import errno
import hashlib
import json
import os
import select
import signal
import socket
import stat
import time
from typing import Any

from mdma.sourceio import SourceChangedError, SourceSnapshot, iterate_source_chunks
from mdma.targets import TargetError

SCHEMA = "mdma.nfs-worker"
VERSION = 1
CHUNK_SIZE = 256 * 1024
PROGRESS_INTERVAL = 1.0
#: How long the controller waits for any worker frame before declaring a stall.
DEFAULT_LIVENESS = 120.0

#: Test-only hook: seconds the worker sleeps before touching the mount.
STALL_ENV = "MDMA_NFS_WORKER_STALL"
#: Optional override for the controller's liveness window (seconds).
LIVENESS_ENV = "MDMA_NFS_WORKER_LIVENESS"


class NfsWorkerError(TargetError):
    """An NFS worker failed or produced an unexpected result."""


class NfsWorkerPendingError(NfsWorkerError):
    """A worker could not be shown to have stopped; its result is unresolved.

    ``cancellation_pending`` is always true: the worker may still hold open
    handles and the retained source claim, so the medium must not be treated
    as free.
    """

    def __init__(self, message: str, pid: int, action: str) -> None:
        super().__init__(message)
        self.pid = pid
        self.action = action
        self.cancellation_pending = True


def _emit(connection, event: str, **fields: Any) -> None:
    connection.send({"schema": SCHEMA, "version": VERSION, "event": event, **fields})


def fd_mount_id(fd: int) -> int | None:
    """Return the kernel mount ID of an open descriptor via ``/proc``.

    Reading ``/proc/self/fdinfo`` is a local operation that never touches the
    NFS server, so it is safe in the controller or in a worker. The mount ID
    distinguishes bind mounts that share a device number but are distinct
    mounts, which a device comparison alone cannot detect.
    """
    try:
        with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as stream:
            for line in stream:
                if line.startswith("mnt_id:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def _require_same_mount(root_mount_id: int | None, child_fd: int) -> None:
    """Reject a child descriptor that is not on the pinned mount."""
    child_mount_id = fd_mount_id(child_fd)
    if root_mount_id is None or child_mount_id is None or child_mount_id != root_mount_id:
        raise TargetError(
            "NFS path crosses a mount boundary; a nested or bind mount is not "
            "part of the bound archive"
        )


def _open_relative(root_fd: int, relative: bytes, flags: int, mode: int = 0o600) -> int:
    """Open ``relative`` under the pinned root, refusing cross-mount paths."""
    parts = relative.split(b"/")
    if not relative or any(part in (b"", b".", b"..") for part in parts):
        raise TargetError("NFS worker relative path must be normalized")
    root_mount_id = fd_mount_id(root_fd)
    if root_mount_id is None:
        raise TargetError("cannot verify the mount identity of the pinned root")
    fd = os.dup(root_fd)
    try:
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            open_flags = flags if last else (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            child = os.open(part, open_flags | os.O_NOFOLLOW, mode, dir_fd=fd)
            try:
                _require_same_mount(root_mount_id, child)
            except TargetError:
                os.close(child)
                raise
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _open_root(
    mount_path: bytes, relative_root: bytes, expected_device: str, expected_mount_id: int
) -> int:
    """Open the mount root in a worker, verifying device and mount identity."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
    try:
        fd = os.open(mount_path, flags)
    except OSError as exc:
        raise TargetError(f"NFS mount path cannot be opened: {exc}") from exc
    try:
        stat_result = os.fstat(fd)
        opened = f"{os.major(stat_result.st_dev)}:{os.minor(stat_result.st_dev)}"
        if opened != expected_device:
            raise TargetError(
                "NFS mount path is not on the expected filesystem; refusing to "
                "treat a nested or unmounted path as the export"
            )
        root_mount_id = fd_mount_id(fd)
        if root_mount_id is None or root_mount_id != expected_mount_id:
            raise TargetError(
                "NFS mount path is not the expected mount; refusing to treat a "
                "nested or unmounted path as the export"
            )
        for part in relative_root.split(b"/") if relative_root else ():
            child = os.open(part, flags, dir_fd=fd)
            try:
                _require_same_mount(root_mount_id, child)
            except TargetError:
                os.close(child)
                raise
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _fsync_ancestors(root_fd: int, relative: bytes) -> None:
    """Synchronize the file's directory chain and the pinned root through NFS."""
    directory = os.path.dirname(relative)
    chain: list[bytes] = []
    current = directory
    while current:
        chain.append(current)
        current = os.path.dirname(current)
    for relative_dir in chain:
        fd = _open_relative(root_fd, relative_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    os.fsync(root_fd)


def _stall() -> None:
    raw = os.environ.get(STALL_ENV, "0")
    try:
        delay = float(raw)
    except ValueError:
        return
    if delay > 0:
        time.sleep(delay)


def _error_frame(exc: BaseException) -> dict:
    errno_value = getattr(exc, "errno", None)
    return {
        "status": "error",
        "error": str(exc),
        "error_type": type(exc).__name__,
        "errno": int(errno_value) if isinstance(errno_value, int) else None,
    }


def stage_worker(
    connection,
    root_fd: int,
    relative: bytes,
    source_path: bytes,
    expected: SourceSnapshot,
    mode: int,
) -> None:
    """Stream one source file into NFS staging, hashing the transferred bytes."""
    try:
        _stall()
        fd = _open_relative(root_fd, relative, os.O_WRONLY | os.O_NOFOLLOW)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise TargetError("NFS staging path is not a regular file")
            _emit(connection, "started", total=expected.size)
            digest = hashlib.sha256()
            byte_count = 0
            last_report = time.monotonic()
            for block in iterate_source_chunks(source_path, expected, CHUNK_SIZE):
                view = memoryview(block)
                while view:
                    written = os.write(fd, view)
                    if written <= 0:
                        raise OSError("short write through the NFS mount")
                    view = view[written:]
                digest.update(block)
                byte_count += len(block)
                now = time.monotonic()
                if now - last_report >= PROGRESS_INTERVAL:
                    _emit(connection, "progress", bytes=byte_count)
                    last_report = now
            os.fchmod(fd, mode)
            os.utime(fd, ns=(expected.mtime_ns, expected.mtime_ns))
            os.fsync(fd)
        finally:
            os.close(fd)
        _fsync_ancestors(root_fd, relative)
        actual = digest.hexdigest()
        if byte_count != expected.size or actual != expected.sha256:
            raise SourceChangedError("source bytes differ from the initial full-file hash")
        _emit(connection, "result", status="ok", sha256=actual, size=byte_count)
    except BaseException as exc:  # noqa: BLE001 - transported to the controller
        _emit(connection, "result", **_error_frame(exc))
    finally:
        connection.close()


def write_worker(connection, root_fd: int, relative: bytes, data: bytes) -> None:
    """Append bytes to a staging file through the frozen mount."""
    try:
        _stall()
        fd = _open_relative(root_fd, relative, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise TargetError("NFS write path is not a regular file")
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError("short write through the NFS mount")
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        _fsync_ancestors(root_fd, relative)
        _emit(connection, "result", status="ok", size=len(data))
    except BaseException as exc:  # noqa: BLE001 - transported to the controller
        _emit(connection, "result", **_error_frame(exc))
    finally:
        connection.close()


def read_worker(connection, root_fd: int, relative: bytes) -> None:
    """Read a complete regular file through the frozen mount."""
    try:
        _stall()
        fd = _open_relative(root_fd, relative, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise TargetError("NFS read path is not a regular file")
            chunks: list[bytes] = []
            while True:
                block = os.read(fd, 1024 * 1024)
                if not block:
                    break
                chunks.append(block)
            data = b"".join(chunks)
        finally:
            os.close(fd)
        _emit(connection, "result", status="ok", data=base64.b64encode(data).decode("ascii"))
    except BaseException as exc:  # noqa: BLE001 - transported to the controller
        _emit(connection, "result", **_error_frame(exc))
    finally:
        connection.close()


def open_root_worker(
    connection,
    mount_path: bytes,
    relative_root: bytes,
    expected_device: str,
    expected_mount_id: int,
) -> None:
    """Open the mount root in a worker and hand the descriptor to the controller."""
    fd = -1
    try:
        _stall()
        fd = _open_root(mount_path, relative_root, expected_device, expected_mount_id)
        connection.send_fd(fd)
        _emit(connection, "result", status="ok")
    except BaseException as exc:  # noqa: BLE001 - transported to the controller
        try:
            connection.send_marker(b"E", None)
        except OSError:  # pragma: no cover - defensive
            pass
        _emit(connection, "result", **_error_frame(exc))
    finally:
        if fd >= 0:
            os.close(fd)
        connection.close()


def _raise_from_frame(frame: dict, action: str) -> None:
    if frame.get("status") == "ok":
        return
    message = frame.get("error") or "unknown worker failure"
    error_type = frame.get("error_type")
    errno_value = frame.get("errno")
    if error_type == "SourceChangedError":
        raise SourceChangedError(message)
    if errno_value is not None:
        if errno_value == errno.ENOENT:
            raise FileNotFoundError(errno.ENOENT, message)
        if errno_value == errno.ELOOP:
            raise OSError(errno.ELOOP, message)
        raise OSError(errno_value, message)
    raise NfsWorkerError(f"NFS {action} worker failed: {message}")


class _SocketWriter:
    """Length-prefixed JSON frames plus optional SCM_RIGHTS fd passing."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._closed = False

    def send(self, value: dict) -> None:
        data = json.dumps(value, separators=(",", ":")).encode("utf-8")
        self._sock.sendall(len(data).to_bytes(4, "big") + data)

    def send_fd(self, fd: int) -> None:
        self.send_marker(b"F", fd)

    def send_marker(self, marker: bytes, fd: int | None) -> None:
        ancillary = []
        if fd is not None:
            fds = array.array("i", [fd])
            ancillary = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, fds)]
        self._sock.sendmsg([marker], ancillary)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._sock.close()
            except OSError:  # pragma: no cover - defensive
                pass


class _SocketReader:
    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._closed = False

    def poll(self, timeout: float) -> bool:
        readable, _w, _x = select.select([self._sock], [], [], timeout)
        return bool(readable)

    def recv(self) -> dict:
        header = self._recv_exact(4)
        length = int.from_bytes(header, "big")
        return json.loads(self._recv_exact(length).decode("utf-8"))

    def recv_marker(self) -> tuple[bytes, int | None]:
        data, ancdata, _flags, _addr = self._sock.recvmsg(1, socket.CMSG_SPACE(4))
        if not data:
            raise EOFError("worker closed the channel")
        fd: int | None = None
        for level, ctype, cdata in ancdata:
            if level == socket.SOL_SOCKET and ctype == socket.SCM_RIGHTS:
                fds = array.array("i")
                count = len(cdata) // fds.itemsize
                fds.frombytes(cdata[: count * fds.itemsize])
                if fds:
                    fd = fds[0]
                    for extra in fds[1:]:
                        os.close(extra)
        return data, fd

    def _recv_exact(self, length: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < length:
            block = self._sock.recv(length - len(chunks))
            if not block:
                raise EOFError("worker frame ended early")
            chunks.extend(block)
        return bytes(chunks)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._sock.close()
            except OSError:  # pragma: no cover - defensive
                pass


class NfsWorkerSupervisor:
    """Spawn, monitor and truthfully report supervised NFS workers.

    Workers are created with a raw ``fork`` over a socket pair so a worker that
    is stuck in the kernel survives the controller's normal exception
    unwinding instead of being silently reaped with the process table, and so
    an opened mount descriptor can be handed back with ``SCM_RIGHTS``. When a
    cancellation or liveness timeout occurs and the worker cannot be shown to
    have exited, the supervisor raises :class:`NfsWorkerPendingError` and
    leaves the worker (and its retained source claim and handles) untouched.
    """

    def __init__(self, liveness_seconds: float = DEFAULT_LIVENESS) -> None:
        override = os.environ.get(LIVENESS_ENV)
        if override:
            try:
                liveness_seconds = float(override)
            except ValueError:
                pass
        self.liveness_seconds = liveness_seconds
        self.last_pid: int | None = None

    def run(self, worker_fn, args: tuple, action: str, liveness: float | None = None, pass_fd=False):
        parent_sock, child_sock = socket.socketpair()
        pid = os.fork()
        if pid == 0:  # pragma: no cover - exercised through the parent
            status = 0
            try:
                parent_sock.close()
                connection = _SocketWriter(child_sock)
                worker_fn(connection, *args)
                connection.close()
            except BaseException:
                status = 1
                try:
                    child_sock.close()
                except OSError:
                    pass
            finally:
                os._exit(status)

        child_sock.close()
        self.last_pid = pid
        reader = _SocketReader(parent_sock)
        window = liveness or self.liveness_seconds
        passed_fd: int | None = None
        try:
            if pass_fd:
                passed_fd = self._wait_for_fd(reader, pid, window, action)
            frame = self._wait_for_result(reader, pid, window, action)
        except KeyboardInterrupt:
            reader.close()
            self._request_stop(pid)
            if not wait_for_exit(pid, timeout=2.0):
                raise NfsWorkerPendingError(
                    "cancellation pending: the NFS worker has not been shown to "
                    f"stop and may still hold its handles (pid {pid})",
                    pid,
                    action,
                ) from None
            raise
        except NfsWorkerPendingError:
            # The worker is left untouched: it may still hold handles and the
            # retained source claim, so the operation stays unconfirmed.
            reader.close()
            raise
        except BaseException:
            reader.close()
            self._reap(pid)
            raise
        reader.close()
        self._reap(pid)
        _raise_from_frame(frame, action)
        return (passed_fd, frame) if pass_fd else frame

    def _wait_for_fd(self, reader, pid: int, liveness: float, action: str) -> int | None:
        if not reader.poll(liveness):
            raise NfsWorkerPendingError(
                "cancellation pending: the NFS worker did not report progress "
                f"for {liveness:.1f}s and has not been shown to stop (pid {pid})",
                pid,
                action,
            )
        try:
            marker, fd = reader.recv_marker()
        except EOFError:
            raise NfsWorkerError(
                f"NFS {action} worker exited without reporting a result"
            ) from None
        if marker == b"F":
            return fd
        if fd is not None:
            os.close(fd)
        return None

    def _wait_for_result(self, reader, pid: int, liveness: float, action: str):
        while True:
            if not reader.poll(liveness):
                raise NfsWorkerPendingError(
                    "cancellation pending: the NFS worker did not report progress "
                    f"for {liveness:.1f}s and has not been shown to stop (pid {pid})",
                    pid,
                    action,
                )
            try:
                frame = reader.recv()
            except EOFError:
                raise NfsWorkerError(
                    f"NFS {action} worker exited without reporting a result"
                ) from None
            event = frame.get("event")
            if event in ("started", "progress"):
                continue
            if event == "result":
                return frame
            raise NfsWorkerError("NFS worker sent an unexpected frame")

    def _request_stop(self, pid: int) -> None:
        force_stop(pid)

    def _reap(self, pid: int) -> None:
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:  # pragma: no cover - defensive
            pass


def wait_for_exit(pid: int, timeout: float = 5.0) -> bool:
    """Best-effort wait for ``pid`` to exit; used by tests and recovery paths."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result, _status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return True
        if result != 0:
            return True
        time.sleep(0.05)
    return False


def force_stop(pid: int) -> None:
    """Request termination of a supervised worker (never assumed successful)."""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
