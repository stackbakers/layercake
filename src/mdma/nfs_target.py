"""NFS targets: mount binding, composite backend and blocked-I/O isolation.

An NFS target moves bytes through a pinned, validated NFS mount while every
authoritative check — synchronization, complete hashing, no-replace
publication and receipts — runs through the independently authenticated SSH
route. A pathname existing locally is never accepted as proof that the
expected export is mounted: the mount is parsed from ``/proc/self/mountinfo``
(including its backslash-escape conventions), its filesystem type, export and
option flags are validated, and its identity is re-checked before every
operation.

The module is split into independent layers so each can be tested on an
unprivileged host:

* mount parsing and profile validation (this section),
* pinned-descriptor mount sessions and the two-way route challenge,
* the composite backend that writes through NFS and commits through SSH,
* lifecycle entry points (``initialize``/``diagnose``).
"""

from __future__ import annotations

import base64
import hashlib
import os
import uuid
from dataclasses import dataclass

from mdma.local_target import (
    IDENTITY_NAME,
    METADATA_DIR,
    TargetDiagnosis,
    parse_target_identity,
)
from mdma.nfs_worker import (
    NfsWorkerPendingError,
    NfsWorkerSupervisor,
    fd_mount_id,
    open_root_worker,
    read_worker,
    stage_worker,
    write_worker,
)
from mdma.sourceio import SourceSnapshot
from mdma.ssh_target import (
    SshTargetBackend,
    SshTargetProfile,
    initialize_ssh_target,
)
from mdma.targets import TargetCapabilities, TargetError
from mdma.ssh_target import validate_host_value

#: Filesystem types accepted as an NFS mount.
NFS_FILESYSTEM_TYPES = frozenset({"nfs", "nfs4"})
#: Mount options that make blocking I/O unbounded and therefore unsupported.
UNSUPPORTED_MOUNT_FLAGS = frozenset({"soft", "softerr"})


def unescape_mount_field(value: bytes) -> bytes:
    """Decode the octal escapes ``/proc/self/mountinfo`` uses in path fields.

    The kernel escapes space (``\\040``), tab (``\\011``), newline (``\\012``)
    and backslash (``\\134``). Only a backslash followed by exactly three
    octal digits is decoded; any other byte, including a lone backslash, is
    kept verbatim.
    """
    out = bytearray()
    index = 0
    length = len(value)
    while index < length:
        byte = value[index]
        if byte == 0x5C and index + 3 < length:
            octal = value[index + 1 : index + 4]
            if len(octal) == 3 and all(0x30 <= digit <= 0x37 for digit in octal):
                out.append(int(octal, 8))
                index += 4
                continue
        out.append(byte)
        index += 1
    return bytes(out)


@dataclass(frozen=True)
class MountRecord:
    """One parsed ``/proc/self/mountinfo`` entry."""

    mount_id: int
    parent_id: int
    device: str
    root: bytes
    mount_point: bytes
    mount_options: frozenset[str]
    filesystem_type: str
    source: bytes
    super_options: frozenset[str]

    def all_options(self) -> frozenset[str]:
        return self.mount_options | self.super_options

    def identity(self) -> tuple:
        """Comparable identity used to detect a replaced mount mid-run."""
        return (
            self.mount_id,
            self.device,
            self.root,
            self.mount_point,
            self.filesystem_type,
            self.source,
        )


def parse_mountinfo(data: bytes) -> list[MountRecord]:
    """Parse raw mountinfo bytes strictly; malformed entries are an error."""
    records: list[MountRecord] = []
    for line in data.split(b"\n"):
        if not line:
            continue
        try:
            separator = line.split().index(b"-")
        except ValueError as exc:
            raise TargetError("cannot parse mount information: missing separator") from exc
        fields = line.split()
        if separator < 6 or len(fields) < separator + 4:
            raise TargetError("cannot parse mount information: unexpected field count")
        try:
            mount_id = int(fields[0])
            parent_id = int(fields[1])
        except ValueError as exc:
            raise TargetError("cannot parse mount information: invalid mount identifier") from exc
        device = fields[2].decode("ascii", "replace")
        root = unescape_mount_field(fields[3])
        mount_point = unescape_mount_field(fields[4])
        mount_options = frozenset(
            option for option in fields[5].decode("ascii", "replace").split(",") if option
        )
        filesystem_type = fields[separator + 1].decode("ascii", "replace")
        source = unescape_mount_field(fields[separator + 2])
        super_options = frozenset(
            option
            for option in fields[separator + 3].decode("ascii", "replace").split(",")
            if option
        )
        records.append(
            MountRecord(
                mount_id=mount_id,
                parent_id=parent_id,
                device=device,
                root=root,
                mount_point=mount_point,
                mount_options=mount_options,
                filesystem_type=filesystem_type,
                source=source,
                super_options=super_options,
            )
        )
    return records


def read_mountinfo(path: str = "/proc/self/mountinfo") -> list[MountRecord]:
    try:
        with open(path, "rb") as stream:
            data = stream.read()
    except OSError as exc:
        raise TargetError(f"cannot inspect mount information: {exc}") from exc
    return parse_mountinfo(data)


def _is_within(mount_point: bytes, path: bytes) -> bool:
    if path == mount_point:
        return True
    trimmed = mount_point.rstrip(b"/")
    return bool(trimmed) and path.startswith(trimmed + b"/")


def _mount_parent_chain(record: MountRecord, by_id: dict[int, MountRecord]) -> set[int]:
    """Mount ids from ``record`` up to the namespace root of the table."""
    chain = {record.mount_id}
    current = by_id.get(record.parent_id)
    while current is not None and current.mount_id not in chain:
        chain.add(current.mount_id)
        current = by_id.get(current.parent_id)
    return chain


def find_mount(records: list[MountRecord], path: bytes) -> MountRecord | None:
    """Return the mount record for the filesystem containing ``path``.

    The most specific (longest) matching mount point wins, matching the
    kernel's own containment rules. The path is normalized lexically only: the
    controller must not resolve symlinks (which would ``lstat`` the NFS path
    and could block on a hard mount), so a mount path is required to be the
    real mount point rather than a symlink to it.

    Mount IDs are unique only until they are reused, so they carry no ordering
    information: a path mounted over (stacked) yields several entries with the
    same most specific mount point, and neither the highest ID nor the list
    order reliably identifies the visible mount. mdma therefore refuses an
    over-mounted path instead of guessing: binding to a covered mount could
    silently write into the hidden archive while the visible one is audited.

    Visibility is checked along the whole ancestor chain. A mount point that is
    mounted over hides the subtree below it while the hidden entry keeps its
    unchanged identity, so an ambiguous ancestor is refused exactly like an
    ambiguous mount path itself. The same holds for a mount that appears for
    the first time on a previously unmounted parent directory: its id is not
    part of the bound mount's parent chain, so the archive below it is no
    longer visible and the binding is refused.
    """
    resolved = os.path.normpath(path)
    matches = [record for record in records if _is_within(record.mount_point, resolved)]
    if not matches:
        return None
    by_id = {record.mount_id: record for record in records}
    most_specific = max(len(record.mount_point) for record in matches)
    target = next(record for record in matches if len(record.mount_point) == most_specific)
    chain = _mount_parent_chain(target, by_id)

    covered_by: dict[bytes, list[MountRecord]] = {}
    for record in matches:
        covered_by.setdefault(record.mount_point, []).append(record)

    for mount_point in sorted(covered_by, key=lambda value: len(value)):
        entries = sorted(covered_by[mount_point], key=lambda r: r.mount_id)
        identifiers = ", ".join(str(record.mount_id) for record in entries)
        if len(entries) > 1:
            if mount_point == resolved:
                raise TargetError(
                    "the configured mount path is covered by multiple mounts "
                    f"(mount ids {identifiers}); an over-mounted path is "
                    "ambiguous and is not used"
                )
            raise TargetError(
                "the configured mount path is below "
                f"{os.fsdecode(mount_point)!r}, which is covered by multiple "
                f"mounts (mount ids {identifiers}); an over-mounted ancestor is "
                "ambiguous and is not used"
            )
        if mount_point == target.mount_point:
            continue
        entry = entries[0]
        if entry.mount_id not in chain:
            raise TargetError(
                "the configured mount path is below "
                f"{os.fsdecode(mount_point)!r}, which is mounted by mount id "
                f"{entry.mount_id} outside the bound mount's parent chain; the "
                "archive below it is not visible on this client"
            )
    return target


@dataclass(frozen=True)
class NfsMountBinding:
    """The validated relationship between a client path and an NFS export."""

    record: MountRecord
    expected_export: str

    def require_supported(self) -> None:
        """Reject wrong filesystem type, wrong export and unsupported flags."""
        filesystem_type = self.record.filesystem_type
        if filesystem_type not in NFS_FILESYSTEM_TYPES:
            raise TargetError(
                f"configured mount path is not an NFS mount (filesystem "
                f"{filesystem_type!r}); refusing to treat a local directory as "
                "an export"
            )
        source = os.fsdecode(self.record.source)
        if source != self.expected_export:
            raise TargetError(
                f"mounted export {source!r} does not match the configured "
                f"export {self.expected_export!r}"
            )
        unsupported = self.record.all_options() & UNSUPPORTED_MOUNT_FLAGS
        if unsupported:
            options = ", ".join(sorted(unsupported))
            raise TargetError(
                f"NFS mount uses unsupported option(s) {options}; soft and "
                "softerr mounts are rejected without changing mount or server "
                "configuration"
            )


def normalize_relative_root(value: bytes) -> bytes:
    """Validate and return a normalized relative subdirectory, or ``b""``."""
    if not value:
        return b""
    if value.startswith(b"/") or b"\x00" in value:
        raise TargetError("nfs relative_root must be a relative path")
    parts = value.split(b"/")
    if any(part in (b"", b".", b"..") for part in parts):
        raise TargetError(
            "nfs relative_root must not contain '.', '..' or empty components"
        )
    return b"/".join(parts)


@dataclass(frozen=True)
class NfsTargetProfile:
    """A validated NFS target bound to a client mount and an SSH server root."""

    mount_path: bytes
    expected_export: str
    server_root: bytes
    ssh_host: str
    relative_root: bytes = b""
    ssh_user: str = ""
    ssh_port: int = 22

    def __post_init__(self) -> None:
        if not os.path.isabs(self.mount_path) or b"\x00" in self.mount_path:
            raise TargetError("nfs mount path must be an absolute client path")
        if (
            not isinstance(self.ssh_port, int)
            or isinstance(self.ssh_port, bool)
            or not 1 <= self.ssh_port <= 65535
        ):
            raise TargetError("nfs ssh port must be an integer in 1..65535")
        if not os.path.isabs(self.server_root) or b"\x00" in self.server_root:
            raise TargetError("nfs server root must be an absolute server path")
        for part in self.mount_path.split(b"/")[1:]:
            if part in (b"", b".", b".."):
                raise TargetError(
                    "nfs mount path must not contain empty, '.' or '..' components"
                )
        for part in self.server_root.split(b"/")[1:]:
            if part in (b"", b".", b".."):
                raise TargetError(
                    "nfs server root must not contain empty, '.' or '..' components"
                )
        if ":" not in self.expected_export or ":/" not in self.expected_export:
            raise TargetError("nfs expected export must look like host:/path")
        validate_host_value("ssh host", self.ssh_host)
        if self.ssh_user:
            validate_host_value("ssh user", self.ssh_user)
        object.__setattr__(
            self, "relative_root", normalize_relative_root(self.relative_root)
        )

    @classmethod
    def from_values(
        cls,
        mount_path: str | bytes,
        expected_export: str,
        server_root: str | bytes,
        ssh_host: str,
        relative_root: str | bytes = "",
        ssh_user: str = "",
        ssh_port: int = 22,
    ) -> NfsTargetProfile:
        return cls(
            mount_path=os.fsencode(mount_path),
            expected_export=expected_export,
            server_root=os.fsencode(server_root),
            ssh_host=ssh_host,
            relative_root=os.fsencode(relative_root) if relative_root else b"",
            ssh_user=ssh_user,
            ssh_port=ssh_port,
        )

    def client_root(self) -> bytes:
        """Absolute client path of the bound archive root."""
        if self.relative_root:
            return os.path.join(self.mount_path, self.relative_root)
        return self.mount_path

    def server_path(self, relative: bytes = b"") -> bytes:
        root = (
            os.path.join(self.server_root, self.relative_root)
            if self.relative_root
            else self.server_root
        )
        return os.path.join(root, relative) if relative else root

    def client_path(self, relative: bytes) -> bytes:
        return os.path.join(self.client_root(), relative)


# ---------------------------------------------------------------------------
# Pinned-descriptor mount session
# ---------------------------------------------------------------------------


class NfsMountSession:
    """A validated NFS mount held open through pinned directory descriptors.

    Every operation opens its path relative to the pinned root descriptor with
    ``O_NOFOLLOW`` and re-validates ``/proc/self/mountinfo`` first. A missing,
    replaced or downgraded mount is therefore detected before any write, and a
    path is never reopened from the top as a plain local directory.
    """

    def __init__(
        self, profile: NfsTargetProfile, mountinfo_reader=None, worker=None
    ) -> None:
        self.profile = profile
        self._reader = mountinfo_reader or read_mountinfo
        self._worker = worker
        self._root_fd: int | None = None
        self._root_mount_id: int | None = None
        self._identity: tuple | None = None
        self.binding: NfsMountBinding | None = None

    def __enter__(self) -> NfsMountSession:
        return self.open()

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def open(self) -> NfsMountSession:
        record = self._validate()
        if self._worker is not None:
            # The mount is opened in a supervised worker so a hard-mount
            # outage cannot block the controller; the descriptor is handed
            # back with SCM_RIGHTS and pinned for the run. No controller-side
            # fstat is performed: the worker already verified device and mount
            # identity, and any NFS metadata syscall could block.
            fd, _frame = self._worker.run(
                open_root_worker,
                (
                    self.profile.mount_path,
                    self.profile.relative_root,
                    record.device,
                    record.mount_id,
                ),
                "open-root",
                pass_fd=True,
            )
            assert fd is not None
        else:
            fd = _open_root_direct(self.profile, record)
        self._root_fd = fd
        self._root_mount_id = record.mount_id
        return self

    def is_open(self) -> bool:
        return self._root_fd is not None

    def _validate(self) -> MountRecord:
        record = find_mount(self._reader(), self.profile.client_root())
        if record is None:
            raise TargetError(
                "configured NFS mount path does not exist on this client; "
                "refusing to write below a possibly unmounted mountpoint"
            )
        binding = NfsMountBinding(record, self.profile.expected_export)
        binding.require_supported()
        self.binding = binding
        if self._identity is None:
            self._identity = record.identity()
        elif record.identity() != self._identity:
            raise TargetError(
                "NFS mount identity changed during the run; affected operations "
                "cannot be confirmed and require reconciliation"
            )
        return record

    def revalidate(self) -> None:
        self._validate()

    def close(self) -> None:
        if self._root_fd is not None:
            os.close(self._root_fd)
            self._root_fd = None
            self._root_mount_id = None

    def _open_relative_raw(self, relative: bytes, flags: int, mode: int = 0o600) -> int:
        if self._root_fd is None or self._root_mount_id is None:
            raise TargetError("NFS mount session is not open")
        parts = relative.split(b"/")
        if any(part in (b"", b".", b"..") for part in parts):
            raise TargetError("NFS relative path must be normalized")
        fd = os.dup(self._root_fd)
        try:
            for index, part in enumerate(parts):
                last = index == len(parts) - 1
                open_flags = flags
                if not last:
                    open_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                child = os.open(part, open_flags | os.O_NOFOLLOW, mode, dir_fd=fd)
                # Mount identity, not device equality: nested bind mounts of
                # the same filesystem share a device but are distinct mounts.
                if fd_mount_id(child) != self._root_mount_id:
                    os.close(child)
                    raise TargetError(
                        "NFS path crosses a mount boundary; a nested or bind "
                        "mount is not part of the bound archive"
                    )
                os.close(fd)
                fd = child
            return fd
        except BaseException:
            os.close(fd)
            raise

    def open_relative(self, relative: bytes, flags: int, mode: int = 0o600) -> int:
        """Re-validate the mount, then open ``relative`` under the pinned root.

        Only used for direct, in-process sessions (for example mount-safety
        tests); the composite backend routes every open through a supervised
        worker so a blocked mount cannot stall the controller.
        """
        self.revalidate()
        return self._open_relative_raw(relative, flags, mode)


def _open_root_direct(profile: NfsTargetProfile, record: MountRecord) -> int:
    """Open the mount root in-process, verifying the expected filesystem.

    Used only when no worker supervisor is supplied (direct sessions and
    tests). The opened descriptor's device and mount identity must match the
    mount's, so a path that was unmounted or replaced between validation and
    open is rejected instead of falling back to the underlying directory.
    """
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
    try:
        fd = os.open(profile.mount_path, flags)
    except OSError as exc:
        raise TargetError(f"NFS mount path cannot be opened: {exc}") from exc
    root_stat = os.fstat(fd)
    root_mount_id = fd_mount_id(fd)
    try:
        opened = f"{os.major(root_stat.st_dev)}:{os.minor(root_stat.st_dev)}"
        if opened != record.device:
            raise TargetError(
                "NFS mount path is not on the expected filesystem; refusing to "
                "treat a nested or unmounted path as the export"
            )
        if root_mount_id is None or root_mount_id != record.mount_id:
            raise TargetError(
                "NFS mount path is not the expected mount; refusing to treat a "
                "nested or unmounted path as the export"
            )
        for part in profile.relative_root.split(b"/") if profile.relative_root else ():
            child = os.open(part, flags, dir_fd=fd)
            if fd_mount_id(child) != root_mount_id:
                os.close(child)
                raise TargetError(
                    "NFS relative root crosses a mount boundary; a nested or "
                    "bind mount is not part of the bound archive"
                )
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


# ---------------------------------------------------------------------------
# Composite backend: NFS writes, SSH commit
# ---------------------------------------------------------------------------


def _ssh_profile_for(profile: NfsTargetProfile) -> SshTargetProfile:
    return SshTargetProfile.from_values(
        host=profile.ssh_host,
        root=profile.server_path(),
        user=profile.ssh_user,
        port=profile.ssh_port,
    )


class NfsTargetBackend:
    """Backend writing bytes through NFS and committing through SSH.

    Only byte movement uses the NFS mount; every authoritative observation
    (staging creation, synchronization, complete hashing, no-replace
    publication, receipts and reads) runs through the SSH route, so a client
    cache can never replace the server-side result.
    """

    def __init__(
        self,
        profile: NfsTargetProfile,
        timeout_seconds: float = 30.0,
        ssh_executable: str = "ssh",
        extra_options: tuple[tuple[str, str], ...] = (),
        mountinfo_reader=None,
        worker_supervisor=None,
    ) -> None:
        self.profile = profile
        self.root = profile.server_path()
        self._mountinfo_reader = mountinfo_reader or read_mountinfo
        self._worker = worker_supervisor or NfsWorkerSupervisor()
        self._ssh = SshTargetBackend(
            _ssh_profile_for(profile), timeout_seconds, ssh_executable, extra_options
        )
        self._session: NfsMountSession | None = None

    # -- identity across backends -----------------------------------------

    def normalized_root(self) -> bytes:
        return os.path.normpath(self.root)

    def root_matches(self, stored_root: bytes) -> bool:
        # The saved plan records the client mount path, while the journal
        # stores the canonical server root used for cross-backend identity;
        # both address the same archive.
        normalized = os.path.normpath(stored_root)
        return normalized in (
            self.normalized_root(),
            os.path.normpath(self.profile.mount_path),
        )

    # -- mount session -----------------------------------------------------

    def open_session(self) -> NfsMountSession:
        if self._session is None:
            self._session = NfsMountSession(
                self.profile, self._mountinfo_reader, self._worker
            )
        if not self._session.is_open():
            self._session.open()
        return self._session

    def _require_session(self) -> NfsMountSession:
        return self.open_session()

    def close(self) -> None:
        if self._session is not None:
            self._session.close()

    # -- client-side byte movement (always via a supervised worker) --------

    def _read_client(self, relative: bytes) -> bytes:
        session = self._require_session()
        session.revalidate()
        frame = self._worker.run(read_worker, (session._root_fd, relative), "read")
        return base64.b64decode(frame["data"])

    def _write_client(self, relative: bytes, data: bytes) -> int:
        # The forward route probe writes into an empty staging file, so an
        # append is byte-identical to an overwrite; the worker fsyncs the file
        # and its directory chain.
        session = self._require_session()
        session.revalidate()
        frame = self._worker.run(
            write_worker, (session._root_fd, relative, bytes(data)), "write"
        )
        return int(frame.get("size", len(data)))

    def _stage_via_worker(
        self,
        relative: bytes,
        source_path: bytes,
        expected: SourceSnapshot,
        mode: int,
    ) -> tuple[str, int]:
        session = self._require_session()
        # Re-validate the mount, then hand the pinned descriptor to a
        # supervised worker so a kernel-blocked write (including its
        # directory-chain synchronization) never blocks the controller. The
        # worker inherits the source claim via fork.
        session.revalidate()
        frame = self._worker.run(
            stage_worker,
            (session._root_fd, relative, os.fsencode(source_path), expected, mode),
            "stage",
        )
        session.revalidate()
        return frame["sha256"], int(frame["size"])

    def _relative(self, staging_path: bytes) -> bytes:
        absolute = os.path.abspath(staging_path)
        try:
            relative = os.path.relpath(absolute, self.root)
        except ValueError as exc:
            raise TargetError("staging path is outside the target root") from exc
        return relative

    # -- contract: validation ---------------------------------------------

    def capabilities(self):
        return self._ssh.capabilities()

    def validate(self) -> TargetCapabilities:
        session = NfsMountSession(
            self.profile, self._mountinfo_reader, self._worker
        ).open()
        try:
            record = session.binding.record
            capabilities = self._ssh.validate()
            return TargetCapabilities(
                filesystem_type=record.filesystem_type,
                device=capabilities.device,
                hardlinks=capabilities.hardlinks,
                file_fsync=capabilities.file_fsync,
                directory_fsync=capabilities.directory_fsync,
            )
        finally:
            session.close()

    # -- contract: read-only observation (authoritative, over SSH) ---------

    def stat_entry(self, relative_path: bytes):
        return self._ssh.stat_entry(relative_path)

    def list_entries(self, relative_path: bytes = b"") -> list[bytes]:
        return self._ssh.list_entries(relative_path)

    def receipt_paths(self, job_id: str | None = None) -> list[bytes]:
        return self._ssh.receipt_paths(job_id)

    def read_receipt(self, relative_path: bytes) -> bytes:
        return self._ssh.read_receipt(relative_path)

    def read_receipts(self, job_id: str | None = None) -> list[bytes]:
        return self._ssh.read_receipts(job_id)

    # -- contract: staging -------------------------------------------------

    def create_staging(self, job_id: str, attempt_id: str) -> bytes:
        return self._ssh.create_staging(job_id, attempt_id)

    def release_staging(self, staging_path: bytes) -> None:
        self._ssh.release_staging(staging_path)

    def write(self, staging_path: bytes, data: bytes) -> int:
        relative = self._relative(staging_path)
        session = self._require_session()
        session.revalidate()
        frame = self._worker.run(
            write_worker, (session._root_fd, relative, bytes(data)), "write"
        )
        session.revalidate()
        return int(frame.get("size", len(data)))

    def stage_from_source(
        self,
        staging_path: bytes,
        source_path: bytes,
        expected: SourceSnapshot,
        mode: int = 0o644,
    ) -> tuple[str, int]:
        return self._stage_via_worker(
            self._relative(staging_path), source_path, expected, mode
        )

    def flush(self, staging_path: bytes) -> None:
        # The mount binding is re-checked before the server-side
        # synchronization: a mount that changed mid-run must not be
        # confirmed, even though the client bytes were already fsynced.
        self._require_session().revalidate()
        # Client bytes are already fsynced by the writer; the authoritative
        # directory and file synchronization happens on the server.
        self._ssh.flush(staging_path)

    # -- contract: verification and publication (over SSH) -----------------

    def hash(self, relative_path: bytes):
        self._require_session().revalidate()
        return self._ssh.hash(relative_path)

    def sync_existing(self, relative_path: bytes) -> None:
        self._require_session().revalidate()
        self._ssh.sync_existing(relative_path)

    def publish_no_replace(self, staging_path: bytes, destination: bytes) -> None:
        # Re-validate the original mount binding before publishing: a mount
        # replaced after staging must stop the confirmation instead of letting
        # the SSH-side publication succeed.
        self._require_session().revalidate()
        self._ssh.publish_no_replace(staging_path, destination)

    def write_receipt(self, job_id: str, group_id: str, attempt_id: str, data: bytes) -> bytes:
        self._require_session().revalidate()
        return self._ssh.write_receipt(job_id, group_id, attempt_id, data)

    def cleanup_owned_staging(self, job_id: str, attempt_id: str) -> None:
        self._ssh.cleanup_owned_staging(job_id, attempt_id)

    def cleanup_job_staging(self, job_id: str) -> list[str]:
        return self._ssh.cleanup_job_staging(job_id)

    # -- route challenge and identity binding ------------------------------

    def _read_identity_client(self) -> dict | None:
        relative = os.path.join(METADATA_DIR, IDENTITY_NAME)
        try:
            data = self._read_client(relative)
        except FileNotFoundError:
            return None
        return parse_target_identity(data)

    def _release_probe(self, job_id: str, attempt_id: str, staging: bytes) -> None:
        """Best-effort cleanup of an owned probe; never mask the caller's error.

        A probe whose writer result is unproven, or that has an ambiguous
        result, is left for safe reconciliation instead of raising from the
        cleanup path.
        """
        try:
            self._ssh.release_staging(staging)
        except (TargetError, OSError):
            pass
        try:
            self._ssh.cleanup_owned_staging(job_id, attempt_id)
        except (TargetError, OSError):
            pass

    def _forward_probe(self, session: NfsMountSession) -> None:
        """Write a nonce through NFS and read it back through SSH."""
        nonce = os.urandom(32).hex().encode("ascii")
        job_id = str(uuid.uuid4())
        attempt_id = str(uuid.uuid4())
        staging = self._ssh.create_staging(job_id, attempt_id)
        relative = self._relative(staging)
        pending = False
        try:
            try:
                self._write_client(relative, nonce)
            except FileNotFoundError as exc:
                raise TargetError(
                    "NFS mount and SSH server root address different targets; "
                    "the SSH-created staging path is not visible through the mount"
                ) from exc
            except NfsWorkerPendingError:
                pending = True
                raise
            # A no-op append records an observed writer result for staging
            # cleanup; the byte content is unchanged.
            self._ssh.write(staging, b"")
            digest, size, _before, _after = self._ssh.hash(relative)
            if digest != hashlib.sha256(nonce).hexdigest() or size != len(nonce):
                raise TargetError(
                    "NFS write was not visible through the SSH route; the NFS "
                    "mount and the SSH server root may address different targets"
                )
        finally:
            # A pending worker may still hold and write the probe, so it is
            # retained; cleanup must never replace the pending error.
            if not pending:
                self._release_probe(job_id, attempt_id, staging)

    def _reverse_probe(self, session: NfsMountSession) -> None:
        """Write a nonce through SSH and read it back through NFS."""
        nonce = os.urandom(32).hex().encode("ascii")
        job_id = str(uuid.uuid4())
        attempt_id = str(uuid.uuid4())
        staging = self._ssh.create_staging(job_id, attempt_id)
        relative = self._relative(staging)
        pending = False
        try:
            self._ssh.write(staging, nonce)
            self._ssh.flush(staging)
            try:
                data = self._read_client(relative)
            except FileNotFoundError as exc:
                raise TargetError(
                    "SSH server root and NFS mount address different targets; "
                    "the SSH-written staging path is not visible through the mount"
                ) from exc
            except NfsWorkerPendingError:
                pending = True
                raise
            if data != nonce:
                raise TargetError(
                    "SSH write was not visible through the NFS mount; the NFS "
                    "mount and the SSH server root may address different targets"
                )
        finally:
            if not pending:
                self._release_probe(job_id, attempt_id, staging)

    def challenge_routes(self) -> str:
        """Prove both routes address the initialized target before a mutating run."""
        session = self.open_session()
        try:
            self._forward_probe(session)
            self._reverse_probe(session)
            ssh_identity = self._ssh._read_identity()
            client_identity = self._read_identity_client()
            if ssh_identity is None or client_identity is None:
                raise TargetError(
                    "target is not initialized; run init-target before importing"
                )
            if ssh_identity["target_uuid"] != client_identity["target_uuid"]:
                raise TargetError(
                    "NFS mount and SSH server root address different initialized targets"
                )
            return ssh_identity["target_uuid"]
        finally:
            session.close()


# ---------------------------------------------------------------------------
# Lifecycle: initialize and diagnose
# ---------------------------------------------------------------------------


def initialize_nfs_target(
    profile: NfsTargetProfile,
    timeout_seconds: float = 30.0,
    ssh_executable: str = "ssh",
    extra_options: tuple[tuple[str, str], ...] = (),
    mountinfo_reader=None,
) -> TargetDiagnosis:
    """Initialize an NFS target after proving both routes address one archive."""
    backend = NfsTargetBackend(
        profile, timeout_seconds, ssh_executable, extra_options, mountinfo_reader
    )
    session = backend.open_session()
    try:
        backend._ssh.capabilities().require_complete()
        # Prove both directions before the persistent target UUID is accepted.
        backend._forward_probe(session)
        backend._reverse_probe(session)
        ssh_diagnosis = initialize_ssh_target(
            _ssh_profile_for(profile), timeout_seconds, ssh_executable, extra_options
        )
        client_identity = backend._read_identity_client()
        if (
            client_identity is None
            or client_identity["target_uuid"] != ssh_diagnosis.target_uuid
        ):
            raise TargetError(
                "NFS mount and SSH server root do not address the same "
                "initialized target"
            )
        return TargetDiagnosis(
            root=backend.root,
            filesystem_type=ssh_diagnosis.filesystem_type,
            initialized=True,
            target_uuid=ssh_diagnosis.target_uuid,
            hardlinks=True,
            file_fsync=True,
            directory_fsync=True,
        )
    finally:
        session.close()


def diagnose_nfs_target(
    profile: NfsTargetProfile,
    timeout_seconds: float = 30.0,
    ssh_executable: str = "ssh",
    extra_options: tuple[tuple[str, str], ...] = (),
    mountinfo_reader=None,
) -> TargetDiagnosis:
    """Inspect an NFS target read-only; never create probes or files."""
    backend = NfsTargetBackend(
        profile, timeout_seconds, ssh_executable, extra_options, mountinfo_reader
    )
    session = backend.open_session()
    try:
        capabilities = backend._ssh.capabilities()
        capabilities.require_complete()
        ssh_identity = backend._ssh._read_identity()
        initialized = ssh_identity is not None
        if initialized:
            client_identity = backend._read_identity_client()
            if (
                client_identity is None
                or client_identity["target_uuid"] != ssh_identity["target_uuid"]
            ):
                raise TargetError(
                    "NFS mount and SSH server root address different targets; "
                    "refusing to trust an ambiguous identity"
                )
            target_uuid = ssh_identity["target_uuid"]
            filesystem_type = ssh_identity.get("filesystem_type") or capabilities.filesystem_type
            hardlinks = bool(ssh_identity["capabilities"]["hardlinks"])
            file_fsync = bool(ssh_identity["capabilities"]["file_fsync"])
            directory_fsync = bool(ssh_identity["capabilities"]["directory_fsync"])
        else:
            target_uuid = None
            filesystem_type = capabilities.filesystem_type
            hardlinks = file_fsync = directory_fsync = None
        return TargetDiagnosis(
            root=backend.root,
            filesystem_type=filesystem_type,
            initialized=initialized,
            target_uuid=target_uuid,
            hardlinks=hardlinks,
            file_fsync=file_fsync,
            directory_fsync=directory_fsync,
        )
    finally:
        session.close()

