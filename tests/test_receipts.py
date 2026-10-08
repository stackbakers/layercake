"""Target-first immutable receipts and local group confirmation."""

from __future__ import annotations

import json
import os
import uuid
from unittest.mock import patch

from mdma.local_target import initialize_local_target
from mdma.receipts import ReceiptError, confirm_group
from mdma.state import StateStore
from mdma.targets import LocalTargetBackend
from tests.helpers import BaseCase


class ReceiptCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.filesystem_patch = patch("mdma.targets.filesystem_type", return_value="ext4")
        self.filesystem_patch.start()
        self.addCleanup(self.filesystem_patch.stop)
        self.target = os.path.join(self.root, "target")
        os.mkdir(self.target)
        initialized = initialize_local_target(self.target)
        self.target_uuid = initialized.target_uuid
        self.backend = LocalTargetBackend(self.target)
        self.store = StateStore(os.path.join(self.root, "state", "state.sqlite3"))
        with patch("mdma.state.filesystem_type", return_value="ext4"):
            self._seed_job()

    def _seed_job(self, *, include_failed_member: bool = False) -> None:
        self.job_id = str(uuid.uuid4())
        self.group_id = "group-one"
        with self.store.transaction() as connection:
            connection.execute(
                "INSERT INTO targets VALUES (?, ?, ?, ?)",
                (self.target_uuid, os.fsencode(self.target), "ext4", "now"),
            )
            connection.execute(
                "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    self.job_id,
                    self.target_uuid,
                    json.dumps({"root": "/card"}),
                    "{}",
                    json.dumps({"target": {"root": self.target}}),
                    "running",
                    "now",
                    "now",
                    None,
                ),
            )
            connection.execute(
                "INSERT INTO groups(job_id, group_id, state) VALUES (?, ?, ?)",
                (self.job_id, self.group_id, "pending"),
            )
            members = [
                (b"DCIM/image.ARW", b"2026/image.arw", "verified", "a" * 64, 100, "time-1"),
                (
                    b"DCIM/image.ARW.xmp",
                    b"2026/image.arw.xmp",
                    "failed" if include_failed_member else "verified",
                    "b" * 64,
                    50,
                    "time-2",
                ),
            ]
            for row in members:
                connection.execute(
                    """
                    INSERT INTO inventory_entries
                    (job_id, source_path, destination_path, group_id, state,
                     source_sha256, size, verified_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (self.job_id, row[0], row[1], self.group_id, *row[2:]),
                )

    def test_receipt_is_persisted_before_local_group_confirmation(self) -> None:
        attempt_id = str(uuid.uuid4())
        receipt_path = confirm_group(
            self.store, self.backend, self.job_id, self.group_id, attempt_id
        )

        data = self.backend.read_receipt(receipt_path)
        receipt = json.loads(data)
        self.assertEqual(receipt["target_uuid"], self.target_uuid)
        self.assertEqual(len(receipt["members"]), 2)
        connection = self.store.connect()
        try:
            self.assertEqual(
                connection.execute(
                    "SELECT state FROM groups WHERE job_id=? AND group_id=?",
                    (self.job_id, self.group_id),
                ).fetchone(),
                ("confirmed",),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT count(*) FROM inventory_entries WHERE job_id=? AND state='confirmed'",
                    (self.job_id,),
                ).fetchone()[0],
                2,
            )
        finally:
            connection.close()

        repeated = confirm_group(
            self.store, self.backend, self.job_id, self.group_id, str(uuid.uuid4())
        )
        self.assertEqual(repeated, receipt_path)

    def test_failed_sidecar_prevents_group_confirmation(self) -> None:
        self.store = StateStore(os.path.join(self.root, "state-failed", "state.sqlite3"))
        with patch("mdma.state.filesystem_type", return_value="ext4"):
            self._seed_job(include_failed_member=True)

        with self.assertRaisesRegex(ReceiptError, "every selected member must be verified"):
            confirm_group(
                self.store, self.backend, self.job_id, self.group_id, str(uuid.uuid4())
            )
        self.assertEqual(self.backend.read_receipts(self.job_id), [])

    def test_target_receipt_write_failure_leaves_group_unconfirmed(self) -> None:
        with patch.object(
            self.backend, "write_receipt", side_effect=OSError("receipt fsync failed")
        ):
            with self.assertRaisesRegex(OSError, "receipt fsync failed"):
                confirm_group(
                    self.store, self.backend, self.job_id, self.group_id, str(uuid.uuid4())
                )
        self._assert_group_pending()

    def test_receipt_readback_failure_leaves_group_unconfirmed(self) -> None:
        read_receipt = self.backend.read_receipt
        calls = 0

        def fail_second_read(relative_path: bytes) -> bytes:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("receipt readback failed")
            return read_receipt(relative_path)

        with patch.object(self.backend, "read_receipt", side_effect=fail_second_read):
            with self.assertRaisesRegex(OSError, "receipt readback failed"):
                confirm_group(
                    self.store, self.backend, self.job_id, self.group_id, str(uuid.uuid4())
                )
        self._assert_group_pending()
        self.assertEqual(calls, 2)
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), 1)

    def _assert_group_pending(self) -> None:
        connection = self.store.connect()
        try:
            self.assertEqual(
                connection.execute(
                    "SELECT state FROM groups WHERE job_id=? AND group_id=?",
                    (self.job_id, self.group_id),
                ).fetchone(),
                ("pending",),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT count(*) FROM receipts WHERE job_id=?", (self.job_id,)
                ).fetchone()[0],
                0,
            )
        finally:
            connection.close()
