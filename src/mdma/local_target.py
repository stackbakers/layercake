"""Initialization and read-only diagnosis for local targets."""

from __future__ import annotations

import json
import os
import stat
import uuid
from dataclasses import dataclass

from mdma.targets import (
    LocalTargetBackend,
    TargetCapabilities,
    TargetError,
    require_durable_capabilities,
)

IDENTITY_NAME = b"target.json"
IDENTITY_VERSION = 1
METADATA_DIR = b".mdma"
STAGING_DIR = b"staging"
RECEIPTS_DIR = b"receipts"


@dataclass(frozen=True)
class TargetDiagnosis:
    root: bytes
    filesystem_type: str
    initialized: bool
    target_uuid: str | None
    hardlinks: bool | None
    file_fsync: bool | None
    directory_fsync: bool | None

    def to_json(self) -> dict:
        return {
            "schema": "mdma.target-diagnosis",
            "version": 1,
            "root": os.fsdecode(self.root),
            "filesystem_type": self.filesystem_type,
            "initialized": self.initialized,
            "target_uuid": self.target_uuid,
            "capabilities": {
                "hardlinks": self.hardlinks,
                "file_fsync": self.file_fsync,
                "directory_fsync": self.directory_fsync,
            },
        }


def _metadata_paths(root: bytes) -> tuple[bytes, bytes, bytes, bytes]:
    metadata = os.path.join(root, METADATA_DIR)
    return (
        metadata,
        os.path.join(metadata, IDENTITY_NAME),
        os.path.join(metadata, STAGING_DIR),
        os.path.join(metadata, RECEIPTS_DIR),
    )


def _ensure_owned_directory(path: bytes, mode: int = 0o700) -> None:
    try:
        os.mkdir(path, mode)
    except FileExistsError:
        try:
            entry = os.lstat(path)
        except OSError as exc:
            raise TargetError(f"target metadata directory cannot be inspected: {exc}") from exc
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
            raise TargetError("target metadata path is not a real directory") from None


def _fsync_directory(path: bytes) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_all(fd: int, data: bytes) -> None:
    remaining = memoryview(data)
    while remaining:
        written = os.write(fd, remaining)
        if written <= 0:
            raise OSError("short write while creating target identity")
        remaining = remaining[written:]


def parse_target_identity(data: bytes) -> dict:
    """Validate raw identity bytes and return the parsed record."""
    try:
        identity = json.loads(data)
    except (UnicodeDecodeError, ValueError) as exc:
        raise TargetError(f"target identity is unreadable or invalid: {exc}") from exc
    if (
        not isinstance(identity, dict)
        or identity.get("schema") != "mdma.target"
        or identity.get("version") != IDENTITY_VERSION
        or not isinstance(identity.get("target_uuid"), str)
    ):
        raise TargetError("target identity has an unknown or invalid schema")
    try:
        parsed_uuid = uuid.UUID(identity["target_uuid"])
    except (ValueError, AttributeError) as exc:
        raise TargetError("target identity contains an invalid UUID") from exc
    if str(parsed_uuid) != identity["target_uuid"]:
        raise TargetError("target identity contains a non-canonical UUID")
    capabilities = identity.get("capabilities")
    if (
        not isinstance(capabilities, dict)
        or any(capabilities.get(key) is not True for key in (
            "hardlinks",
            "file_fsync",
            "directory_fsync",
        ))
    ):
        raise TargetError("target identity does not record all required capabilities")
    return identity


def _read_identity(identity_path: bytes) -> dict | None:
    try:
        entry = os.lstat(identity_path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise TargetError(f"target identity cannot be inspected: {exc}") from exc
    if stat.S_ISLNK(entry.st_mode) or not stat.S_ISREG(entry.st_mode):
        raise TargetError("target identity is not a regular file")
    try:
        with open(identity_path, "rb") as stream:
            data = stream.read()
    except OSError as exc:
        raise TargetError(f"target identity is unreadable or invalid: {exc}") from exc
    return parse_target_identity(data)


def probe_write_capabilities(root: bytes) -> TargetCapabilities:
    """Exercise hardlink and persistence primitives using only probe-owned files."""
    base = os.path.join(root, METADATA_DIR, STAGING_DIR)
    probe_id = uuid.uuid4().hex.encode("ascii")
    source = os.path.join(base, b".probe-" + probe_id)
    linked = source + b".link"
    fd = -1
    source_created = False
    link_created = False
    file_fsync = False
    directory_fsync = False
    hardlinks = False
    try:
        fd = os.open(source, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        source_created = True
        _write_all(fd, b"mdma-target-capability-probe")
        os.fsync(fd)
        file_fsync = True
        os.close(fd)
        fd = -1

        os.link(source, linked, follow_symlinks=False)
        link_created = True
        source_stat = os.stat(source, follow_symlinks=False)
        linked_stat = os.stat(linked, follow_symlinks=False)
        if source_stat.st_ino != linked_stat.st_ino or source_stat.st_dev != linked_stat.st_dev:
            raise TargetError("target hardlink capability probe did not preserve file identity")
        hardlinks = True

        _fsync_directory(base)
        directory_fsync = True
        return TargetCapabilities(
            filesystem_type=LocalTargetBackend(root).validate().filesystem_type,
            device=os.stat(root, follow_symlinks=False).st_dev,
            hardlinks=hardlinks,
            file_fsync=file_fsync,
            directory_fsync=directory_fsync,
        )
    finally:
        if fd >= 0:
            os.close(fd)
        if link_created:
            os.unlink(linked)
        if source_created:
            os.unlink(source)
        if link_created or source_created:
            _fsync_directory(base)


def initialize_local_target(root: str | bytes) -> TargetDiagnosis:
    """Initialize a local target without replacing an existing identity."""
    backend = LocalTargetBackend(root)
    initial = backend.validate()
    root_path = backend.root
    metadata, identity_path, staging, receipts = _metadata_paths(root_path)
    _ensure_owned_directory(metadata)
    _ensure_owned_directory(staging)
    _ensure_owned_directory(receipts)
    _fsync_directory(metadata)
    _fsync_directory(root_path)

    capabilities = probe_write_capabilities(root_path)
    require_durable_capabilities(capabilities)
    identity = _read_identity(identity_path)
    if identity is None:
        identity = {
            "schema": "mdma.target",
            "version": IDENTITY_VERSION,
            "target_uuid": str(uuid.uuid4()),
            "filesystem_type": capabilities.filesystem_type,
            "capabilities": {
                "hardlinks": capabilities.hardlinks,
                "file_fsync": capabilities.file_fsync,
                "directory_fsync": capabilities.directory_fsync,
            },
        }
        data = (json.dumps(identity, sort_keys=True, separators=(",", ":")) + "\n").encode()
        fd = -1
        created = False
        try:
            fd = os.open(
                identity_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
            )
            created = True
            _write_all(fd, data)
            os.fsync(fd)
            os.close(fd)
            fd = -1
            _fsync_directory(metadata)
        except FileExistsError:
            identity = _read_identity(identity_path)
            if identity is None:
                raise TargetError("target identity appeared but could not be read") from None
        except OSError as exc:
            if created:
                os.unlink(identity_path)
            raise TargetError(f"cannot persist target identity: {exc}") from exc
        finally:
            if fd >= 0:
                os.close(fd)

    require_durable_capabilities(capabilities)
    return TargetDiagnosis(
        root=root_path,
        filesystem_type=initial.filesystem_type,
        initialized=True,
        target_uuid=identity["target_uuid"],
        hardlinks=capabilities.hardlinks,
        file_fsync=capabilities.file_fsync,
        directory_fsync=capabilities.directory_fsync,
    )


def diagnose_local_target(root: str | bytes) -> TargetDiagnosis:
    """Inspect target metadata without creating or modifying any file."""
    backend = LocalTargetBackend(root)
    capabilities = backend.validate()
    _metadata, identity_path, staging, receipts = _metadata_paths(backend.root)
    identity = _read_identity(identity_path)
    initialized = identity is not None
    if initialized:
        for path in (staging, receipts):
            try:
                entry = os.lstat(path)
            except OSError as exc:
                raise TargetError(f"initialized target directory is unavailable: {exc}") from exc
            if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
                raise TargetError("initialized target directory is not a real directory")
        hardlinks = identity["capabilities"]["hardlinks"]
        file_fsync = identity["capabilities"]["file_fsync"]
        directory_fsync = identity["capabilities"]["directory_fsync"]
        target_uuid = identity["target_uuid"]
    else:
        hardlinks = file_fsync = directory_fsync = None
        target_uuid = None
    return TargetDiagnosis(
        root=backend.root,
        filesystem_type=capabilities.filesystem_type,
        initialized=initialized,
        target_uuid=target_uuid,
        hardlinks=hardlinks,
        file_fsync=file_fsync,
        directory_fsync=directory_fsync,
    )
