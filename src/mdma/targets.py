"""Target backend contracts and local-filesystem capability checks."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from mdma.sourceio import SourceSnapshot, copy_source_and_hash

NETWORK_FILESYSTEMS = frozenset({"nfs", "nfs4", "cifs", "smb3", "sshfs"})


class TargetError(Exception):
    """A target is unsafe or does not provide the required capabilities."""


class TargetUnavailableError(TargetError):
    """A configured target root is currently unavailable."""


class TargetIntegrityError(TargetError):
    """A target file changed or could not be read consistently while verifying it."""


@dataclass(frozen=True)
class TargetCapabilities:
    filesystem_type: str
    device: int
    hardlinks: bool | None
    file_fsync: bool | None
    directory_fsync: bool | None


def require_durable_capabilities(capabilities: TargetCapabilities) -> None:
    """Reject targets missing any primitive required for safe publication."""
    missing = [
        name
        for name in ("hardlinks", "file_fsync", "directory_fsync")
        if getattr(capabilities, name) is not True
    ]
    if missing:
        raise TargetError(
            "target lacks required durability capabilities: " + ", ".join(missing)
        )


class TargetBackend(Protocol):
    """Operations required by the verified-import lifecycle."""

    root: bytes

    def validate(self) -> TargetCapabilities: ...

    def stat_entry(self, relative_path: bytes) -> os.stat_result | None: ...

    def list_entries(self, relative_path: bytes = b"") -> list[bytes]: ...

    def read_receipts(self, job_id: str | None = None) -> list[bytes]: ...

    def receipt_paths(self, job_id: str | None = None) -> list[bytes]: ...

    def read_receipt(self, relative_path: bytes) -> bytes: ...

    def create_staging(self, job_id: str, attempt_id: str) -> bytes: ...

    def release_staging(self, staging_path: bytes) -> None: ...

    def write(self, staging_path: bytes, data: bytes) -> int: ...

    def stage_from_source(
        self,
        staging_path: bytes,
        source_path: bytes,
        expected: SourceSnapshot,
        mode: int = 0o644,
    ) -> tuple[str, int]: ...

    def flush(self, staging_path: bytes) -> None: ...

    def hash(self, relative_path: bytes) -> tuple[str, int, os.stat_result, os.stat_result]: ...

    def sync_existing(self, relative_path: bytes) -> None: ...

    def publish_no_replace(self, staging_path: bytes, destination: bytes) -> None: ...

    def write_receipt(self, job_id: str, group_id: str, attempt_id: str, data: bytes) -> bytes: ...

    def cleanup_owned_staging(self, job_id: str, attempt_id: str) -> None: ...

    def cleanup_job_staging(self, job_id: str) -> list[str]: ...

    def normalized_root(self) -> bytes:
        """Comparable identity of the target root across backend kinds."""
        ...

    def root_matches(self, stored_root: bytes) -> bool:
        """Whether a stored target root denotes the same target."""
        ...


def _unescape_mount_path(value: str) -> str:
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def filesystem_type(path: bytes) -> str:
    """Return the filesystem type of the mount containing ``path``."""
    resolved = os.path.realpath(path)
    try:
        mount_info = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
    except OSError as exc:
        raise TargetError(f"cannot inspect mount type for target: {exc}") from exc

    matches: list[tuple[int, str]] = []
    for line in mount_info.splitlines():
        fields = line.split()
        try:
            separator = fields.index("-")
            mount_point = os.fsencode(_unescape_mount_path(fields[4]))
            fs_type = fields[separator + 1]
        except (ValueError, IndexError) as exc:
            raise TargetError("cannot parse target filesystem mount information") from exc
        if resolved == mount_point or resolved.startswith(mount_point.rstrip(b"/") + b"/"):
            matches.append((len(mount_point), fs_type))
    if not matches:
        raise TargetError("cannot identify the filesystem containing the target")
    return max(matches)[1]


def _check_no_symlink_path(root: bytes) -> None:
    if not os.path.isabs(root):
        raise TargetError("target root must be an absolute path")
    current = b"/"
    for component in root.split(b"/"):
        if not component:
            continue
        current = os.path.join(current, component)
        try:
            mode = os.lstat(current).st_mode
        except FileNotFoundError as exc:
            raise TargetUnavailableError("target path cannot be inspected: target root is unavailable") from exc
        except OSError as exc:
            raise TargetError(f"target path cannot be inspected: {exc}") from exc
        if stat.S_ISLNK(mode):
            raise TargetError("target path contains a symlink component")


@dataclass
class LocalTargetBackend:
    """Local backend guarded by filesystem and path capability checks."""

    root: bytes
    _active_staging: dict[str, int] = field(default_factory=dict, init=False, repr=False)

    def __init__(self, root: str | bytes) -> None:
        self.root = os.fsencode(root)
        self._active_staging = {}

    def normalized_root(self) -> bytes:
        return os.path.realpath(self.root)

    def root_matches(self, stored_root: bytes) -> bool:
        return os.path.realpath(stored_root) == os.path.realpath(self.root)

    def validate(self) -> TargetCapabilities:
        _check_no_symlink_path(self.root)
        try:
            root_stat = os.stat(self.root, follow_symlinks=False)
        except OSError as exc:
            raise TargetError(f"target root cannot be inspected: {exc}") from exc
        if not stat.S_ISDIR(root_stat.st_mode):
            raise TargetError("target root is not a directory")

        fs_type = filesystem_type(self.root)
        if fs_type.lower() in NETWORK_FILESYSTEMS or fs_type.lower().startswith("fuse.sshfs"):
            raise TargetError(
                f"network-mounted target filesystem {fs_type!r} is not supported"
            )
        return TargetCapabilities(
            filesystem_type=fs_type,
            device=root_stat.st_dev,
            hardlinks=None,
            file_fsync=None,
            directory_fsync=None,
        )

    def _relative_path(self, relative_path: bytes) -> bytes:
        if not isinstance(relative_path, bytes):
            raise TypeError("backend paths must be raw bytes")
        if (
            not relative_path
            or relative_path.startswith(b"/")
            or b"\x00" in relative_path
            or any(part in (b"", b".", b"..") for part in relative_path.split(b"/"))
        ):
            raise TargetError("backend path must be a normalized root-relative path")
        return relative_path

    def _absolute_path(self, relative_path: bytes) -> bytes:
        return os.path.join(self.root, self._relative_path(relative_path))

    def _check_parent_directories(self, relative_path: bytes) -> bool:
        parts = self._relative_path(relative_path).split(b"/")[:-1]
        current = self.root
        root_device = os.stat(self.root, follow_symlinks=False).st_dev
        for component in parts:
            current = os.path.join(current, component)
            try:
                entry = os.lstat(current)
            except FileNotFoundError:
                return False
            if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
                raise TargetError("target path contains a symlink or non-directory component")
            if entry.st_dev != root_device:
                raise TargetError("target contains a nested filesystem boundary")
        return True

    def _sync_directory(self, path: bytes) -> None:
        fd = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            if not stat.S_ISDIR(os.fstat(fd).st_mode):
                raise TargetError("required synchronization path is not a directory")
            os.fsync(fd)
        finally:
            os.close(fd)

    def _sync_ancestors(self, directory: bytes) -> None:
        root = os.path.realpath(self.root)
        current = os.path.abspath(directory)
        while True:
            entry = os.lstat(current)
            if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
                raise TargetError("directory synchronization path is not a real directory")
            if entry.st_dev != os.stat(self.root, follow_symlinks=False).st_dev:
                raise TargetError("target contains a nested filesystem boundary")
            self._sync_directory(current)
            if current == root:
                return
            parent = os.path.dirname(current)
            if parent == current or not (current.startswith(root.rstrip(b"/") + b"/")):
                raise TargetError("directory synchronization escaped the target root")
            current = parent

    def _ensure_directories(self, relative_directory: bytes) -> bytes:
        relative_directory = self._relative_path(relative_directory)
        current = self.root
        for component in relative_directory.split(b"/"):
            parent = current
            current = os.path.join(current, component)
            try:
                os.mkdir(current, 0o700)
            except FileExistsError:
                pass
            entry = os.lstat(current)
            if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
                raise TargetError("target directory component is not a real directory")
            root_device = os.stat(self.root, follow_symlinks=False).st_dev
            if entry.st_dev != root_device:
                raise TargetError("target contains a nested filesystem boundary")
            self._sync_directory(current)
            self._sync_ancestors(parent)
        return current

    def _staging_relative(self, staging_path: bytes) -> bytes:
        absolute = os.path.abspath(staging_path)
        try:
            relative = os.path.relpath(absolute, self.root)
        except ValueError as exc:
            raise TargetError("staging path is outside the target root") from exc
        relative = self._relative_path(relative)
        if not relative.startswith(b".mdma/staging/"):
            raise TargetError("staging path is outside the owned staging directory")
        return relative

    def stat_entry(self, relative_path: bytes) -> os.stat_result | None:
        if not self._check_parent_directories(relative_path):
            return None
        path = self._absolute_path(relative_path)
        try:
            return os.lstat(path)
        except FileNotFoundError:
            return None

    def list_entries(self, relative_path: bytes = b"") -> list[bytes]:
        if relative_path:
            if not self._check_parent_directories(relative_path):
                raise TargetError("target directory does not exist")
            path = self._absolute_path(relative_path)
        else:
            path = self.root
        entry = os.lstat(path)
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
            raise TargetError("cannot list a target entry that is not a real directory")
        return sorted(os.listdir(path))

    def read_receipts(self, job_id: str | None = None) -> list[bytes]:
        return [self.read_receipt(path) for path in self.receipt_paths(job_id)]

    def receipt_paths(self, job_id: str | None = None) -> list[bytes]:
        receipt_root = os.path.join(self.root, b".mdma", b"receipts")
        try:
            root_stat = os.lstat(receipt_root)
        except FileNotFoundError:
            return []
        if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
            raise TargetError("receipt root is not a real directory")
        if job_id is not None:
            try:
                if str(uuid.UUID(job_id)) != job_id:
                    raise ValueError
            except (ValueError, AttributeError) as exc:
                raise TargetError("job identifier must be a canonical UUID") from exc
            scan_root = os.path.join(receipt_root, job_id.encode("ascii"))
            if not os.path.exists(scan_root):
                return []
        else:
            scan_root = receipt_root

        found: list[bytes] = []

        def walk(directory: bytes) -> None:
            entry = os.lstat(directory)
            if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
                raise TargetError("receipt tree contains a non-directory or symlink")
            for name in sorted(os.listdir(directory)):
                child = os.path.join(directory, name)
                child_stat = os.lstat(child)
                if stat.S_ISLNK(child_stat.st_mode):
                    raise TargetError("receipt tree contains a symlink")
                if stat.S_ISDIR(child_stat.st_mode):
                    walk(child)
                elif stat.S_ISREG(child_stat.st_mode) and name.endswith(b".json"):
                    found.append(os.path.relpath(child, self.root))
                else:
                    raise TargetError("receipt tree contains an unsupported entry")

        walk(scan_root)
        return found

    def read_receipt(self, relative_path: bytes) -> bytes:
        relative_path = self._relative_path(relative_path)
        if not relative_path.startswith(b".mdma/receipts/"):
            raise TargetError("receipt path is outside the owned receipt directory")
        path = self._absolute_path(relative_path)
        current = self.root
        for component in relative_path.split(b"/"):
            current = os.path.join(current, component)
            entry = os.lstat(current)
            if stat.S_ISLNK(entry.st_mode):
                raise TargetError("receipt path contains a symlink")
        if not stat.S_ISREG(entry.st_mode):
            raise TargetError("receipt path is not a regular file")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            before = os.fstat(fd)
            chunks: list[bytes] = []
            while True:
                block = os.read(fd, 1024 * 1024)
                if not block:
                    break
                chunks.append(block)
            after = os.fstat(fd)
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
            ):
                raise TargetError("receipt changed while being read")
            data = b"".join(chunks)
            if len(data) != before.st_size:
                raise TargetError("receipt read returned an incomplete byte count")
            return data
        finally:
            os.close(fd)

    def create_staging(self, job_id: str, attempt_id: str) -> bytes:
        for identifier in (job_id, attempt_id):
            try:
                if str(uuid.UUID(identifier)) != identifier:
                    raise ValueError
            except (ValueError, AttributeError) as exc:
                raise TargetError("job and attempt identifiers must be canonical UUIDs") from exc

        base = self._ensure_directories(b".mdma/staging/" + job_id.encode("ascii"))
        attempt_directory = os.path.join(base, attempt_id.encode("ascii"))
        os.mkdir(attempt_directory, 0o700)
        self._sync_directory(attempt_directory)
        self._sync_ancestors(base)
        lock_path = os.path.join(attempt_directory, b".owner.lock")
        lock_fd = os.open(
            lock_path,
            os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._active_staging[attempt_id] = lock_fd
            owner_data = json.dumps(
                {"schema": "mdma.staging-owner", "version": 1, "job_id": job_id,
                 "attempt_id": attempt_id, "pid": os.getpid()},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii") + b"\n"
            owner_path = os.path.join(attempt_directory, b"owner.json")
            owner_fd = os.open(
                owner_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            try:
                view = memoryview(owner_data)
                while view:
                    written = os.write(owner_fd, view)
                    if written <= 0:
                        raise OSError("short write while creating staging ownership record")
                    view = view[written:]
                os.fsync(owner_fd)
            finally:
                os.close(owner_fd)
            self._sync_directory(attempt_directory)

            data_path = os.path.join(attempt_directory, b"data")
            fd = os.open(
                data_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            os.close(fd)
            self._sync_ancestors(attempt_directory)
            return data_path
        except BaseException:
            self.release_staging(os.path.join(attempt_directory, b"data"))
            raise

    def release_staging(self, staging_path: bytes) -> None:
        relative = self._staging_relative(staging_path)
        attempt_id = relative.split(b"/")[-2].decode("ascii")
        fd = self._active_staging.pop(attempt_id, None)
        if fd is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def write(self, staging_path: bytes, data: bytes) -> int:
        relative = self._staging_relative(staging_path)
        path = self._absolute_path(relative)
        fd = os.open(
            path,
            os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise TargetError("staging file is not a regular file")
            return os.write(fd, data)
        finally:
            os.close(fd)

    def stage_from_source(
        self,
        staging_path: bytes,
        source_path: bytes,
        expected: SourceSnapshot,
        mode: int = 0o644,
    ) -> tuple[str, int]:
        """Copy a stable source into staging while hashing the stream."""
        fd = os.open(
            staging_path,
            os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            stream_hash, copied_size = copy_source_and_hash(source_path, fd, expected)
            os.fchmod(fd, mode)
            os.utime(fd, ns=(expected.mtime_ns, expected.mtime_ns))
        finally:
            os.close(fd)
        return stream_hash, copied_size

    def flush(self, staging_path: bytes) -> None:
        relative = self._staging_relative(staging_path)
        path = self._absolute_path(relative)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise TargetError("staging file is not a regular file")
            os.fsync(fd)
        finally:
            os.close(fd)
        self._sync_ancestors(os.path.dirname(path))

    def hash(self, relative_path: bytes) -> tuple[str, int, os.stat_result, os.stat_result]:
        self._check_parent_directories(relative_path)
        path = self._absolute_path(relative_path)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise TargetError("target hash path is not a regular file")
            digest = hashlib.sha256()
            byte_count = 0
            while True:
                block = os.read(fd, 1024 * 1024)
                if not block:
                    break
                digest.update(block)
                byte_count += len(block)
            after = os.fstat(fd)
            current_path = os.stat(path, follow_symlinks=False)
            before_attrs = (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            )
            after_attrs = (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            )
            path_attrs = (
                current_path.st_dev,
                current_path.st_ino,
                current_path.st_size,
                current_path.st_mtime_ns,
                current_path.st_ctime_ns,
            )
            if before_attrs != after_attrs or before_attrs != path_attrs:
                raise TargetIntegrityError("target file changed while it was being hashed")
            if byte_count != before.st_size:
                raise TargetIntegrityError("target hash read returned an incomplete byte count")
            return digest.hexdigest(), byte_count, before, after
        finally:
            os.close(fd)

    def sync_existing(self, relative_path: bytes) -> None:
        if not self._check_parent_directories(relative_path):
            raise TargetError("existing target candidate parent does not exist")
        path = self._absolute_path(relative_path)
        entry = os.lstat(path)
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISREG(entry.st_mode):
            raise TargetError("existing target candidate is not a regular file")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            before = os.fstat(fd)
            if (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            ) != (
                entry.st_dev,
                entry.st_ino,
                entry.st_size,
                entry.st_mtime_ns,
                entry.st_ctime_ns,
            ):
                raise TargetError("existing target candidate changed before synchronization")
            os.fsync(fd)
            after = os.fstat(fd)
            if (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            ) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ):
                raise TargetError("existing target candidate changed during synchronization")
        finally:
            os.close(fd)
        self._sync_ancestors(os.path.dirname(path))

    def publish_no_replace(self, staging_path: bytes, destination: bytes) -> None:
        staging_rel = self._staging_relative(staging_path)
        staging_full = self._absolute_path(staging_rel)
        destination = self._relative_path(destination)
        parent_rel, leaf = (
            destination.rsplit(b"/", 1) if b"/" in destination else (b"", destination)
        )
        parent = self._ensure_directories(parent_rel) if parent_rel else self.root
        stage_stat = os.lstat(staging_full)
        if stat.S_ISLNK(stage_stat.st_mode) or not stat.S_ISREG(stage_stat.st_mode):
            raise TargetError("publication staging path is not a regular file")
        if stage_stat.st_dev != os.stat(parent, follow_symlinks=False).st_dev:
            raise TargetError("staging and destination are on different filesystems")
        final_path = os.path.join(parent, leaf)
        os.link(staging_full, final_path, follow_symlinks=False)
        self._sync_ancestors(parent)

    def write_receipt(self, job_id: str, group_id: str, attempt_id: str, data: bytes) -> bytes:
        for identifier in (job_id, attempt_id):
            try:
                if str(uuid.UUID(identifier)) != identifier:
                    raise ValueError
            except (ValueError, AttributeError) as exc:
                raise TargetError("job and attempt identifiers must be canonical UUIDs") from exc
        try:
            parsed = json.loads(data)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise TargetError(f"receipt payload is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise TargetError("receipt payload must be a JSON object")

        group_key = hashlib.sha256(group_id.encode("utf-8")).hexdigest().encode("ascii")
        receipt_directory = (
            b".mdma/receipts/" + job_id.encode("ascii") + b"/" + group_key
        )
        self._ensure_directories(receipt_directory)
        staging_path = self.create_staging(job_id, attempt_id)
        try:
            offset = 0
            while offset < len(data):
                written = self.write(staging_path, data[offset:])
                if written <= 0:
                    raise OSError("short write while staging receipt")
                offset += written
            self.flush(staging_path)
            staging_rel = os.path.relpath(staging_path, self.root)
            staged_hash, staged_size, _before, _after = self.hash(staging_rel)
            if staged_hash != hashlib.sha256(data).hexdigest() or staged_size != len(data):
                raise TargetError("staged receipt failed full-content verification")

            receipt_path = (
                receipt_directory + b"/" + attempt_id.encode("ascii") + b".json"
            )
            self.publish_no_replace(staging_path, receipt_path)
            readback = self.read_receipt(receipt_path)
            if readback != data:
                raise TargetError("published receipt readback differs from the written payload")
            return receipt_path
        finally:
            self.release_staging(staging_path)

    def cleanup_owned_staging(self, job_id: str, attempt_id: str) -> None:
        for identifier in (job_id, attempt_id):
            try:
                if str(uuid.UUID(identifier)) != identifier:
                    raise ValueError
            except (ValueError, AttributeError) as exc:
                raise TargetError("job and attempt identifiers must be canonical UUIDs") from exc
        relative = (
            b".mdma/staging/"
            + job_id.encode("ascii")
            + b"/"
            + attempt_id.encode("ascii")
        )
        job_directory = self._absolute_path(relative.rsplit(b"/", 1)[0])
        attempt_directory = self._absolute_path(relative)
        try:
            entry = os.lstat(attempt_directory)
        except FileNotFoundError:
            return
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
            raise TargetError("owned staging attempt is not a real directory")

        owner_path = os.path.join(attempt_directory, b"owner.json")
        lock_path = os.path.join(attempt_directory, b".owner.lock")
        try:
            with open(owner_path, "rb") as stream:
                owner = json.load(stream)
        except (OSError, ValueError) as exc:
            raise TargetError(f"staging ownership record is unavailable: {exc}") from exc
        if (
            not isinstance(owner, dict)
            or owner.get("schema") != "mdma.staging-owner"
            or owner.get("version") != 1
            or owner.get("job_id") != job_id
            or owner.get("attempt_id") != attempt_id
            or not isinstance(owner.get("pid"), int)
        ):
            raise TargetError("staging ownership record does not match the requested attempt")

        try:
            lock_fd = os.open(
                lock_path,
                os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
            )
        except OSError as exc:
            raise TargetError(f"staging ownership lock is unavailable: {exc}") from exc
        try:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise TargetError("staging attempt is still active; leaving it untouched") from exc

            allowed = {b"data", b"owner.json", b".owner.lock"}
            names = set(os.listdir(attempt_directory))
            if (
                not names.issubset(allowed)
                or b"owner.json" not in names
                or b".owner.lock" not in names
            ):
                raise TargetError(
                    "staging attempt contains unrecognized entries; leaving it untouched"
                )
            for name in names:
                child = os.path.join(attempt_directory, name)
                child_stat = os.lstat(child)
                if stat.S_ISLNK(child_stat.st_mode) or not stat.S_ISREG(child_stat.st_mode):
                    raise TargetError(
                        "staging attempt contains a non-regular entry; leaving it untouched"
                    )
            for name in (b"data", b"owner.json"):
                if name in names:
                    os.unlink(os.path.join(attempt_directory, name))
            os.unlink(lock_path)
            os.rmdir(attempt_directory)
            self._sync_ancestors(job_directory)
            try:
                os.rmdir(job_directory)
            except OSError:
                return
            self._sync_ancestors(os.path.dirname(job_directory))
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def cleanup_job_staging(self, job_id: str) -> list[str]:
        """Clean owned, inactive attempts for one job and report unknown artifacts."""
        try:
            if str(uuid.UUID(job_id)) != job_id:
                raise ValueError
        except (ValueError, AttributeError) as exc:
            raise TargetError("job identifier must be a canonical UUID") from exc
        relative = b".mdma/staging/" + job_id.encode("ascii")
        if not self._check_parent_directories(relative):
            return []
        job_directory = self._absolute_path(relative)
        try:
            entry = os.lstat(job_directory)
        except FileNotFoundError:
            return []
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
            raise TargetError("job staging path is not a real directory")
        unresolved: list[str] = []
        for attempt_name in sorted(os.listdir(job_directory)):
            try:
                attempt_id = attempt_name.decode("ascii")
                if str(uuid.UUID(attempt_id)) != attempt_id:
                    raise ValueError
            except (ValueError, UnicodeDecodeError, AttributeError):
                unresolved.append(f"unrecognized staging entry {attempt_name!r}")
                continue
            try:
                self.cleanup_owned_staging(job_id, attempt_id)
            except (OSError, TargetError) as exc:
                unresolved.append(f"{attempt_id}: {exc}")
        return unresolved
