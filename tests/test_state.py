"""SQLite journal migrations, durability settings and restart behavior."""

from __future__ import annotations

import os
import sqlite3
from unittest.mock import patch

from mdma.state import STATE_SCHEMA_VERSION, StateError, StateStore
from tests.helpers import BaseCase


class StateStoreCase(BaseCase):
    def store(self) -> StateStore:
        return StateStore(os.path.join(self.root, "state", "state.sqlite3"))

    def test_schema_migrates_with_foreign_keys_wal_and_full_sync(self) -> None:
        connection = self.store().connect()
        try:
            self.assertEqual(
                connection.execute("PRAGMA user_version").fetchone()[0],
                STATE_SCHEMA_VERSION,
            )
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(connection.execute("PRAGMA synchronous").fetchone()[0], 2)
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            self.assertTrue(
                {"targets", "jobs", "inventory_entries", "groups", "transfers", "receipts",
                 "audit_observations", "content_index"}.issubset(tables)
            )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("job", "missing-target", "{}", "{}", "{}", "running", "now", "now", None),
                )
        finally:
            connection.close()

    def test_schema_migration_rolls_back_on_failure(self) -> None:
        store = self.store()

        def fail_after_ddl(connection: sqlite3.Connection) -> None:
            connection.execute(
                "CREATE TABLE temporary_migration_table (value TEXT)"
            )
            raise RuntimeError("injected migration failure")

        with patch.object(store, "_apply_v1", side_effect=fail_after_ddl):
            with self.assertRaisesRegex(RuntimeError, "injected migration failure"):
                store.connect()

        connection = sqlite3.connect(store.path)
        try:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 0)
            names = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            self.assertNotIn("temporary_migration_table", names)
        finally:
            connection.close()

    def test_unknown_schema_version_is_rejected(self) -> None:
        store = self.store()
        os.makedirs(store.path.parent)
        connection = sqlite3.connect(store.path)
        connection.execute("PRAGMA user_version=999")
        connection.close()

        with self.assertRaisesRegex(StateError, "unsupported journal schema version 999"):
            store.connect()

    def test_v1_state_migrates_transactionally_to_content_index(self) -> None:
        """Old local state migrates to schema 2 without losing committed rows."""
        store = self.store()
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO targets VALUES (?, ?, ?, ?)",
                ("uuid-1", b"/tmp/archive", "ext4", "2026-01-01T00:00:00+00:00"),
            )
            connection.execute(
                "INSERT INTO jobs(job_id, target_uuid, source_descriptor, saved_plan,"
                " effective_config, status, created_at, updated_at)"
                " VALUES ('job-1', 'uuid-1', '{}', '{}', '{}', 'completed', 'now', 'now')"
            )
        # Force the database back to the previous schema version as an older
        # binary would have left it.
        connection = sqlite3.connect(store.path)
        connection.execute("DROP TABLE content_index")
        connection.execute(f"PRAGMA user_version={STATE_SCHEMA_VERSION - 1}")
        connection.commit()
        connection.close()

        reopened = store.connect()
        try:
            self.assertEqual(
                reopened.execute("PRAGMA user_version").fetchone()[0],
                STATE_SCHEMA_VERSION,
            )
            self.assertEqual(
                reopened.execute("SELECT count(*) FROM jobs").fetchone()[0], 1
            )
            self.assertEqual(
                reopened.execute("SELECT count(*) FROM targets").fetchone()[0], 1
            )
            columns = {
                row[1] for row in reopened.execute("PRAGMA table_info(content_index)")
            }
            self.assertEqual(
                columns, {"target_uuid", "sha256", "size", "path", "indexed_at"}
            )
        finally:
            reopened.close()

    def test_v2_migration_rolls_back_on_failure(self) -> None:
        store = self.store()
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO targets VALUES (?, ?, ?, ?)",
                ("uuid-1", b"/tmp/archive", "ext4", "2026-01-01T00:00:00+00:00"),
            )
        connection = sqlite3.connect(store.path)
        connection.execute("DROP TABLE content_index")
        connection.execute(f"PRAGMA user_version={STATE_SCHEMA_VERSION - 1}")
        connection.commit()
        connection.close()

        def fail_v2(connection: sqlite3.Connection) -> None:
            raise RuntimeError("injected v2 migration failure")

        with patch.object(store, "_apply_v2", side_effect=fail_v2):
            with self.assertRaisesRegex(RuntimeError, "injected v2 migration failure"):
                store.connect()

        connection = sqlite3.connect(store.path)
        try:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(
                connection.execute("SELECT count(*) FROM targets").fetchone()[0], 1
            )
        finally:
            connection.close()

    def test_committed_journal_state_survives_reopen(self) -> None:
        store = self.store()
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO targets VALUES (?, ?, ?, ?)",
                ("target-id", b"/archive", "ext4", "2026-10-08T00:00:00Z"),
            )
        connection = store.connect()
        try:
            target = connection.execute(
                "SELECT target_uuid, root FROM targets"
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(target, ("target-id", b"/archive"))

    def test_transaction_rolls_back_on_error(self) -> None:
        store = self.store()
        with self.assertRaisesRegex(RuntimeError, "abort"):
            with store.transaction() as connection:
                connection.execute(
                    "INSERT INTO targets VALUES (?, ?, ?, ?)",
                    ("target-id", b"/archive", "ext4", "now"),
                )
                raise RuntimeError("abort")
        connection = store.connect()
        try:
            self.assertEqual(connection.execute("SELECT count(*) FROM targets").fetchone()[0], 0)
        finally:
            connection.close()

    def test_network_mounted_state_storage_is_rejected_before_creation(self) -> None:
        path = os.path.join(self.root, "nfs", "state.sqlite3")
        store = StateStore(path)
        with patch("mdma.state.filesystem_type", return_value="nfs4"):
            with self.assertRaisesRegex(StateError, "network-mounted state filesystem"):
                store.connect()
        self.assertFalse(os.path.exists(os.path.dirname(path)))
