"""Local, versioned SQLite journal for verified import jobs."""

from __future__ import annotations

import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mdma.targets import NETWORK_FILESYSTEMS, TargetError, filesystem_type

STATE_SCHEMA_VERSION = 3


class StateError(Exception):
    """The local import journal is invalid or unavailable."""


def default_state_path() -> Path:
    home = os.environ.get("XDG_STATE_HOME")
    if home:
        return Path(home) / "mdma" / "state.sqlite3"
    return Path.home() / ".local" / "state" / "mdma" / "state.sqlite3"


def _ensure_private_directory(path: bytes) -> None:
    if not os.path.isabs(path):
        raise StateError("state directory must be an absolute path")
    current = b"/"
    for component in path.split(b"/"):
        if not component:
            continue
        current = os.path.join(current, component)
        try:
            os.mkdir(current, 0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise StateError(f"cannot create local state directory: {exc}") from exc
        try:
            entry = os.lstat(current)
        except OSError as exc:
            raise StateError(f"cannot inspect local state directory: {exc}") from exc
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
            raise StateError("state path contains a symlink or non-directory component")


class StateStore:
    """Owns schema migration and SQLite durability settings."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path) if path is not None else default_state_path()
        if not self.path.is_absolute():
            raise StateError("state database path must be absolute")

    def _prepare_path(self) -> bytes:
        db_path = os.fsencode(self.path)
        directory = os.path.dirname(db_path)
        probe = directory
        while not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                raise StateError("cannot locate an existing state directory ancestor")
            probe = parent
        try:
            fs_type = filesystem_type(probe)
        except TargetError as exc:
            raise StateError(str(exc)) from exc
        if fs_type.lower() in NETWORK_FILESYSTEMS or fs_type.lower().startswith("fuse.sshfs"):
            raise StateError(f"network-mounted state filesystem {fs_type!r} is not supported")

        _ensure_private_directory(directory)
        try:
            fs_type = filesystem_type(directory)
        except TargetError as exc:
            raise StateError(str(exc)) from exc
        if fs_type.lower() in NETWORK_FILESYSTEMS or fs_type.lower().startswith("fuse.sshfs"):
            raise StateError(f"network-mounted state filesystem {fs_type!r} is not supported")
        entry = os.lstat(db_path) if os.path.lexists(db_path) else None
        if entry is not None and (stat.S_ISLNK(entry.st_mode) or not stat.S_ISREG(entry.st_mode)):
            raise StateError("state database path is not a regular file")
        if entry is None:
            try:
                fd = os.open(
                    db_path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
            except FileExistsError:
                entry = os.lstat(db_path)
                if stat.S_ISLNK(entry.st_mode) or not stat.S_ISREG(entry.st_mode):
                    raise StateError("state database path is not a regular file") from None
            else:
                os.close(fd)
        return db_path

    def connect(self) -> sqlite3.Connection:
        db_path = self._prepare_path()
        try:
            connection = sqlite3.connect(
                db_path,
                timeout=30.0,
                isolation_level=None,
            )
        except sqlite3.Error as exc:
            raise StateError(f"cannot open local import journal: {exc}") from exc
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            current_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if current_version not in (0, 1, 2, STATE_SCHEMA_VERSION):
                raise StateError(
                    f"unsupported journal schema version {current_version}; "
                    f"this mdma supports up to {STATE_SCHEMA_VERSION}"
                )
            mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode.lower() != "wal":
                raise StateError(f"journal refused WAL mode (reported {mode!r})")
            connection.execute("PRAGMA synchronous=FULL")
            self._migrate(connection, current_version)
            return connection
        except BaseException:
            connection.close()
            raise

    def _migrate(self, connection: sqlite3.Connection, version: int) -> None:
        if version == STATE_SCHEMA_VERSION:
            return
        if version not in (0, 1, 2):
            raise StateError(f"no migration path from journal schema version {version}")
        try:
            connection.execute("BEGIN EXCLUSIVE")
            if version == 0:
                self._apply_v1(connection)
            if version <= 1:
                self._apply_v2(connection)
            if version <= 2:
                self._apply_v3(connection)
            connection.execute(f"PRAGMA user_version={STATE_SCHEMA_VERSION}")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise

    def _apply_v1(self, connection: sqlite3.Connection) -> None:
        statements = (
            """
            CREATE TABLE targets (
                target_uuid TEXT PRIMARY KEY,
                root BLOB NOT NULL,
                filesystem_type TEXT NOT NULL,
                initialized_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE jobs (
                job_id TEXT PRIMARY KEY,
                target_uuid TEXT NOT NULL REFERENCES targets(target_uuid),
                source_descriptor TEXT NOT NULL,
                saved_plan TEXT NOT NULL,
                effective_config TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_verified_at TEXT
            )
            """,
            """
            CREATE TABLE inventory_entries (
                job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
                source_path BLOB NOT NULL,
                destination_path BLOB,
                group_id TEXT,
                state TEXT NOT NULL,
                source_sha256 TEXT,
                size INTEGER,
                issue TEXT,
                verified_at TEXT,
                PRIMARY KEY (job_id, source_path)
            )
            """,
            """
            CREATE TABLE groups (
                job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
                group_id TEXT NOT NULL,
                state TEXT NOT NULL,
                receipt_path BLOB,
                confirmed_at TEXT,
                PRIMARY KEY (job_id, group_id)
            )
            """,
            """
            CREATE TABLE transfers (
                transfer_id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
                source_path BLOB NOT NULL,
                destination_path BLOB NOT NULL,
                attempt_id TEXT NOT NULL,
                state TEXT NOT NULL,
                sha256 TEXT,
                size INTEGER,
                updated_at TEXT NOT NULL,
                UNIQUE (job_id, source_path, attempt_id)
            )
            """,
            """
            CREATE TABLE receipts (
                receipt_path BLOB PRIMARY KEY,
                job_id TEXT NOT NULL,
                group_id TEXT NOT NULL,
                target_uuid TEXT NOT NULL REFERENCES targets(target_uuid),
                sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (job_id, group_id)
                    REFERENCES groups(job_id, group_id) ON DELETE CASCADE
            )
            """,
            """
            CREATE TABLE audit_observations (
                observation_id INTEGER PRIMARY KEY,
                job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
                observed_at TEXT NOT NULL,
                detail TEXT NOT NULL
            )
            """,
        )
        for statement in statements:
            connection.execute(statement)

    def _apply_v2(self, connection: sqlite3.Connection) -> None:
        """Add the target-scoped content index (verification candidates only).

        The index key is target UUID plus full hash and byte size; every
        matching path is retained so no global canonical file is chosen.
        """
        connection.execute(
            """
            CREATE TABLE content_index (
                target_uuid TEXT NOT NULL REFERENCES targets(target_uuid) ON DELETE CASCADE,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                path BLOB NOT NULL,
                indexed_at TEXT NOT NULL,
                PRIMARY KEY (target_uuid, sha256, size, path)
            )
            """
        )

    def _apply_v3(self, connection: sqlite3.Connection) -> None:
        """Durably record open receipt-recovery rejections per job.

        An open rejection is only lifted when the same receipt path parses
        successfully again; removing the damaged file never restores the
        missing mapping.
        """
        connection.execute(
            """
            CREATE TABLE recovery_rejections (
                receipt_path BLOB PRIMARY KEY,
                job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
                rejected_at TEXT NOT NULL,
                detail TEXT NOT NULL
            )
            """
        )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
