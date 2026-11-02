"""Local, versioned SQLite journal for verified import jobs."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mdma.targets import NETWORK_FILESYSTEMS, TargetError, filesystem_type

STATE_SCHEMA_VERSION = 9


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
            if current_version not in (0, 1, 2, 3, 4, 5, 6, 7, 8, STATE_SCHEMA_VERSION):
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
        if version not in (0, 1, 2, 3, 4, 5, 6, 7, 8):
            raise StateError(f"no migration path from journal schema version {version}")
        try:
            connection.execute("BEGIN EXCLUSIVE")
            # Another process may have migrated while this connection waited.
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4, 5, 6, 7, 8, STATE_SCHEMA_VERSION):
                raise StateError(f"unsupported journal schema version {version}")
            if version == 0:
                self._apply_v1(connection)
            if version <= 1:
                self._apply_v2(connection)
            if version <= 2:
                self._apply_v3(connection)
            if version <= 3:
                self._apply_v4(connection)
            if version <= 4:
                self._apply_v5(connection)
            if version <= 5:
                self._apply_v6(connection)
            if version <= 6:
                self._apply_v7(connection)
            if version <= 7:
                self._apply_v8(connection)
            if version <= 8:
                self._apply_v9(connection)
            connection.execute(f"PRAGMA user_version={STATE_SCHEMA_VERSION}")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise

    def _apply_v9(self, connection: sqlite3.Connection) -> None:
        # Manual attempts have their own IDs and need no associated import job.
        connection.execute("ALTER TABLE service_removals RENAME TO service_removals_v7")
        connection.execute("""CREATE TABLE service_removals (
            job_id TEXT REFERENCES service_jobs(job_id), identity TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('intent', 'unmounted', 'failed')),
            result TEXT, action_id TEXT UNIQUE,
            UNIQUE (job_id, identity),
            CHECK (job_id IS NOT NULL OR action_id IS NOT NULL),
            CHECK ((status = 'intent' AND result IS NULL) OR
                   (status IN ('unmounted', 'failed') AND result IS NOT NULL)))""")
        connection.execute("""INSERT INTO service_removals(job_id,identity,status,result)
            SELECT job_id,identity,status,result FROM service_removals_v7 ORDER BY rowid""")
        connection.execute("DROP TABLE service_removals_v7")

    def begin_manual_removal(self, action_id: str, identity: list) -> None:
        encoded = json.dumps(identity, ensure_ascii=True, separators=(',', ':'))
        with self.transaction() as connection:
            connection.execute("INSERT INTO service_removals(action_id,identity,status) VALUES (?,?,'intent')",
                               (action_id, encoded))

    def finish_manual_removal(self, action_id: str, status: str, result: dict) -> None:
        if status not in ('unmounted', 'failed'):
            raise ValueError('invalid removal status')
        with self.transaction() as connection:
            connection.execute("UPDATE service_removals SET status=?,result=? WHERE action_id=? AND status='intent'",
                               (status, json.dumps(result, ensure_ascii=True), action_id))

    def _apply_v8(self, connection: sqlite3.Connection) -> None:
        connection.execute("""CREATE TABLE service_events (
            job_id TEXT NOT NULL REFERENCES service_jobs(job_id) ON DELETE CASCADE,
            sequence INTEGER NOT NULL,
            snapshot TEXT NOT NULL,
            PRIMARY KEY (job_id, sequence)
        )""")
        # Older versions retained only the latest observation.
        connection.execute("""INSERT INTO service_events(job_id, sequence, snapshot)
            SELECT job_id, sequence, snapshot FROM service_jobs
            WHERE sequence > 0 AND snapshot IS NOT NULL""")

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

    def _apply_v4(self, connection: sqlite3.Connection) -> None:
        connection.execute("""CREATE TABLE service_jobs (
            job_id TEXT PRIMARY KEY, core_job_id TEXT REFERENCES jobs(job_id),
            insertion_id TEXT NOT NULL, profile TEXT NOT NULL, request TEXT NOT NULL,
            device_number INTEGER NOT NULL, claim_key TEXT NOT NULL,
            outcome TEXT NOT NULL, phase TEXT NOT NULL, sequence INTEGER NOT NULL DEFAULT 0,
            cancel_requested INTEGER NOT NULL DEFAULT 0, snapshot TEXT NOT NULL DEFAULT '{}',
            current_attempt TEXT NOT NULL)""")
        connection.execute("""CREATE TABLE worker_attempts (
            attempt_id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES service_jobs(job_id),
            boot_id TEXT, pid INTEGER, start_ticks INTEGER, claim_key TEXT NOT NULL,
            lifecycle TEXT NOT NULL)""")

    def _apply_v5(self, connection: sqlite3.Connection) -> None:
        connection.execute("""CREATE TABLE service_insertions (
            insertion_id TEXT PRIMARY KEY, identity TEXT NOT NULL UNIQUE,
            profile TEXT NOT NULL, job_id TEXT REFERENCES service_jobs(job_id),
            state TEXT NOT NULL, error TEXT)""")

    def _apply_v6(self, connection: sqlite3.Connection) -> None:
        # Preserve insertion history; identical observable devices can recur.
        connection.execute("ALTER TABLE service_insertions RENAME TO service_insertions_v5")
        connection.execute("""CREATE TABLE service_insertions (
            insertion_id TEXT PRIMARY KEY, identity TEXT NOT NULL,
            profile TEXT NOT NULL, job_id TEXT REFERENCES service_jobs(job_id),
            state TEXT NOT NULL, error TEXT)""")
        connection.execute("INSERT INTO service_insertions SELECT * FROM service_insertions_v5")
        connection.execute("DROP TABLE service_insertions_v5")
        connection.execute("CREATE INDEX service_insertions_identity ON service_insertions(identity)")
        connection.execute("ALTER TABLE service_jobs ADD COLUMN inventory_fingerprint TEXT")
        connection.execute("ALTER TABLE service_jobs ADD COLUMN configuration_fingerprint TEXT")
        connection.execute("ALTER TABLE service_jobs ADD COLUMN confirmed_job_id TEXT REFERENCES service_jobs(job_id)")

    def _apply_v7(self, connection: sqlite3.Connection) -> None:
        # An unresolved intent is deliberately retained across daemon restarts.
        connection.execute("""CREATE TABLE service_removals (
            job_id TEXT NOT NULL REFERENCES service_jobs(job_id),
            identity TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('intent', 'unmounted', 'failed')),
            result TEXT,
            PRIMARY KEY (job_id, identity),
            CHECK ((status = 'intent' AND result IS NULL) OR
                   (status IN ('unmounted', 'failed') AND result IS NOT NULL))
        )""")

    def begin_removal(self, job_id: str, identity: list) -> bool:
        """Persist an intent once; existing intents must never be retried implicitly."""
        encoded = json.dumps(identity, ensure_ascii=True, separators=(',', ':'))
        with self.transaction() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO service_removals(job_id,identity,status) VALUES (?,?,'intent')",
                (job_id, encoded),
            )
            return cursor.rowcount == 1

    def finish_removal(self, job_id: str, identity: list, status: str, result: dict) -> bool:
        """Record a completed attempt without changing the core backup result."""
        if status not in ('unmounted', 'failed'):
            raise ValueError('invalid removal status')
        encoded = json.dumps(identity, ensure_ascii=True, separators=(',', ':'))
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE service_removals SET status=?,result=? "
                "WHERE job_id=? AND identity=? AND status='intent'",
                (status, json.dumps(result, ensure_ascii=True), job_id, encoded),
            )
            return cursor.rowcount == 1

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
