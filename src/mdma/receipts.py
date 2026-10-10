"""Target-first group receipts and local transactional confirmation."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from mdma import barriers
from mdma.models import encode_path
from mdma.state import StateError, StateStore
from mdma.targets import TargetBackend


class ReceiptError(StateError):
    """A group does not have sufficient durable evidence to confirm."""


def _group_snapshot(
    store: StateStore, job_id: str, group_id: str
) -> tuple[dict, list[dict]]:
    connection = store.connect()
    try:
        job = connection.execute(
            """
            SELECT target_uuid, source_descriptor, effective_config
            FROM jobs WHERE job_id=?
            """,
            (job_id,),
        ).fetchone()
        group = connection.execute(
            "SELECT state, receipt_path FROM groups WHERE job_id=? AND group_id=?",
            (job_id, group_id),
        ).fetchone()
        if job is None or group is None:
            raise ReceiptError("job or group is not present in the local journal")
        if group[0] == "confirmed":
            if group[1] is None:
                raise ReceiptError("confirmed group has no recorded target receipt")
            return {
                "already_confirmed": True,
                "receipt_path": bytes(group[1]),
                "target_uuid": job[0],
            }, []
        rows = connection.execute(
            """
            SELECT source_path, destination_path, state, source_sha256, size, verified_at
            FROM inventory_entries
            WHERE job_id=? AND group_id=?
            ORDER BY source_path
            """,
            (job_id, group_id),
        ).fetchall()
        if not rows:
            raise ReceiptError("group has no selected inventory members")
        members = []
        for source_path, destination_path, state, digest, size, verified_at in rows:
            if (
                state != "verified"
                or destination_path is None
                or not digest
                or size is None
                or verified_at is None
            ):
                raise ReceiptError("group is incomplete; every selected member must be verified")
            members.append(
                {
                    "source_path": encode_path(bytes(source_path)),
                    "destination_path": encode_path(bytes(destination_path)),
                    "size": size,
                    "sha256": digest,
                    "verified_at": verified_at,
                }
            )
        receipt = {
            "schema": "mdma.group-receipt",
            "version": 1,
            "job_id": job_id,
            "group_id": group_id,
            "target_uuid": job[0],
            "source_descriptor": json.loads(job[1]),
            "effective_config": json.loads(job[2]),
            "members": members,
            "receipt_created_at": datetime.now(UTC).isoformat(),
        }
        return receipt, members
    finally:
        connection.close()


def confirm_group(
    store: StateStore,
    backend: TargetBackend,
    job_id: str,
    group_id: str,
    attempt_id: str,
) -> bytes:
    """Persist an immutable target receipt before committing local confirmation."""
    snapshot, _members = _group_snapshot(store, job_id, group_id)
    if snapshot.get("already_confirmed"):
        receipt_path = snapshot["receipt_path"]
        backend.sync_existing(receipt_path)
        data = backend.read_receipt(receipt_path)
        if json.loads(data).get("target_uuid") != snapshot["target_uuid"]:
            raise ReceiptError("recorded receipt target identity does not match the job")
        return receipt_path

    payload = (
        json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")

    receipt_path: bytes | None = None
    parsed: dict | None = None
    for candidate_path in backend.receipt_paths(job_id):
        backend.sync_existing(candidate_path)
        candidate_data = backend.read_receipt(candidate_path)
        try:
            candidate = json.loads(candidate_data)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        comparable = dict(candidate)
        comparable.pop("receipt_created_at", None)
        expected = dict(snapshot)
        expected.pop("receipt_created_at", None)
        comparable["members"] = [
            {key: value for key, value in member.items() if key != "verified_at"}
            for member in comparable.get("members", [])
        ]
        expected["members"] = [
            {key: value for key, value in member.items() if key != "verified_at"}
            for member in expected["members"]
        ]
        if comparable == expected:
            receipt_path = candidate_path
            parsed = candidate
            break

    if receipt_path is None:
        receipt_path = backend.write_receipt(job_id, group_id, attempt_id, payload)
        readback = backend.read_receipt(receipt_path)
        try:
            parsed = json.loads(readback)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ReceiptError(f"target receipt readback is invalid: {exc}") from exc
        if readback != payload or parsed != snapshot:
            raise ReceiptError("target receipt readback does not match the submitted evidence")
    else:
        readback = backend.read_receipt(receipt_path)
        if json.loads(readback) != parsed:
            raise ReceiptError("existing target receipt changed during reconciliation")
    receipt_digest = hashlib.sha256(readback).hexdigest()
    created_at = parsed["receipt_created_at"]
    confirmation_time = datetime.now(UTC).isoformat()

    # Test-only synchronization point: the target receipt is durable and the
    # local journal commit has NOT started yet.
    barriers.reach(barriers.TARGET_RECEIPT)

    with store.transaction() as connection:
        group = connection.execute(
            "SELECT state FROM groups WHERE job_id=? AND group_id=?",
            (job_id, group_id),
        ).fetchone()
        if group is None or group[0] == "confirmed":
            raise ReceiptError("group changed while its target receipt was being persisted")
        incomplete = connection.execute(
            """
            SELECT count(*) FROM inventory_entries
            WHERE job_id=? AND group_id=?
              AND (state!='verified' OR destination_path IS NULL
                   OR source_sha256 IS NULL OR size IS NULL OR verified_at IS NULL)
            """,
            (job_id, group_id),
        ).fetchone()[0]
        if incomplete:
            raise ReceiptError("group changed and is no longer fully verified")
        connection.execute(
            """
            INSERT OR IGNORE INTO receipts
                (receipt_path, job_id, group_id, target_uuid, sha256, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (receipt_path, job_id, group_id, snapshot["target_uuid"], receipt_digest, created_at),
        )
        connection.execute(
            """
            UPDATE groups SET state='confirmed', receipt_path=?, confirmed_at=?
            WHERE job_id=? AND group_id=?
            """,
            (receipt_path, confirmation_time, job_id, group_id),
        )
        connection.execute(
            """
            UPDATE inventory_entries SET state='confirmed'
            WHERE job_id=? AND group_id=? AND state='verified'
            """,
            (job_id, group_id),
        )
        connection.execute(
            "UPDATE jobs SET updated_at=?, last_verified_at=? WHERE job_id=?",
            (confirmation_time, confirmation_time, job_id),
        )
        local_receipt = connection.execute(
            """
            SELECT sha256, target_uuid FROM receipts
            WHERE receipt_path=? AND job_id=? AND group_id=?
            """,
            (receipt_path, job_id, group_id),
        ).fetchone()
        local_group = connection.execute(
            "SELECT state FROM groups WHERE job_id=? AND group_id=?",
            (job_id, group_id),
        ).fetchone()
        if (
            local_receipt != (receipt_digest, snapshot["target_uuid"])
            or local_group != ("confirmed",)
        ):
            raise ReceiptError("local receipt readback failed before transaction commit")
    return receipt_path
