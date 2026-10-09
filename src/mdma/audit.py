"""Archive indexing, fresh audits, receipt recovery and deletion eligibility.

Index entries are verification candidates only: they never authorize
skipping, eligibility or deletion by themselves. Historical receipts record
what was verified at import time; any current statement requires a fresh
read of the actual bytes. No command in this module ever deletes, renames or
rewrites source or archive media.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from mdma.config import EffectiveConfig
from mdma.grouping import classify_files
from mdma.inventory import scan_tree
from mdma.local_target import diagnose_local_target
from mdma.models import PLAN_SCHEMA, PLAN_VERSION, decode_path, encode_path
from mdma.planner import plan_import
from mdma.registry import is_sidecar_extension, lookup_media
from mdma.sourceio import SourceChangedError, hash_source
from mdma.state import StateError, StateStore
from mdma.targets import (
    LocalTargetBackend,
    TargetError,
    TargetIntegrityError,
)
from mdma.transfer import DestinationConflictError, VerificationError, verify_existing_candidate

INTERNAL_NAMESPACE = b".mdma"

INDEX_SCHEMA = "mdma.archive-index"
VERIFY_SCHEMA = "mdma.verify-result"
ELIGIBILITY_SCHEMA = "mdma.eligibility-result"
OBSERVATION_SCHEMA = "mdma.audit-observation"
RECEIPT_SCHEMA = "mdma.group-receipt"
RECEIPT_VERSION = 1

# Entry statuses for target audits.
AUDIT_VERIFIED = "verified"
AUDIT_MISSING = "missing"
AUDIT_UNREADABLE = "unreadable"
AUDIT_REPLACED = "replaced"
AUDIT_CORRUPTED = "corrupted"
AUDIT_UNSTABLE = "unstable"

_FAILED_AUDIT_STATUSES = frozenset(
    {AUDIT_MISSING, AUDIT_UNREADABLE, AUDIT_REPLACED, AUDIT_CORRUPTED, AUDIT_UNSTABLE}
)

HEX_DIGITS = frozenset("0123456789abcdef")


class AuditError(StateError):
    """An archive audit cannot be performed safely."""


class ReceiptRejected(AuditError):
    """A target receipt is malformed, unsupported or not trustworthy."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _display(value: bytes) -> str:
    return value.decode("utf-8", "backslashreplace")


def _require_canonical_uuid(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ReceiptRejected(f"receipt field {field_name!r} must be a UUID string")
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError) as exc:
        raise ReceiptRejected(f"receipt field {field_name!r} is not a valid UUID") from exc
    if str(parsed) != value:
        raise ReceiptRejected(f"receipt field {field_name!r} is not a canonical UUID")
    return value


def safe_relative_path(value: bytes, *, allow_internal: bool = False) -> bytes:
    """Validate a root-relative, normalized archive path.

    Absolute paths, ``..`` components, empty components and paths entering
    the internal ``.mdma`` namespace are rejected so a recorded receipt can
    never direct reads outside the target root.
    """
    if not isinstance(value, bytes) or not value:
        raise ReceiptRejected("receipt path must be a non-empty byte string")
    if value.startswith(b"/") or value.endswith(b"/") or b"\x00" in value:
        raise ReceiptRejected(f"receipt path {_display(value)!r} is not root-relative")
    parts = value.split(b"/")
    if any(part in (b"", b".", b"..") for part in parts):
        raise ReceiptRejected(f"receipt path {_display(value)!r} is not normalized")
    if not allow_internal and parts[0] == INTERNAL_NAMESPACE:
        raise ReceiptRejected(
            f"receipt path {_display(value)!r} enters the internal target namespace"
        )
    return value


def _require_sha256(value: object, field_name: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or not set(value) <= HEX_DIGITS
    ):
        raise ReceiptRejected(f"receipt field {field_name!r} is not a lowercase SHA-256")
    return value


def _require_size(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ReceiptRejected(f"receipt field {field_name!r} must be a non-negative integer")
    return value


def _require_timestamp(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ReceiptRejected(f"receipt field {field_name!r} must be a timestamp string")
    return value


def _require_encoded_path(value: object, field_name: str, **kwargs: bool) -> bytes:
    if not isinstance(value, dict) or not isinstance(value.get("b64"), str):
        raise ReceiptRejected(f"receipt field {field_name!r} must be an encoded path")
    try:
        raw = decode_path(value)
    except Exception as exc:  # base64 or key errors from untrusted data
        raise ReceiptRejected(f"receipt field {field_name!r} is not decodable") from exc
    return safe_relative_path(raw, **kwargs)


def _require_encoded_record(value: object, field_name: str) -> bytes:
    """Decode a recorded path that is historical data, not a read target.

    Recorded source roots are absolute on the original machine. They are
    never used for I/O here, so only decode safety (no NUL) is enforced.
    """
    if not isinstance(value, dict) or not isinstance(value.get("b64"), str):
        raise ReceiptRejected(f"receipt field {field_name!r} must be an encoded path")
    try:
        raw = decode_path(value)
    except Exception as exc:
        raise ReceiptRejected(f"receipt field {field_name!r} is not decodable") from exc
    if b"\x00" in raw or not raw:
        raise ReceiptRejected(f"receipt field {field_name!r} is not a usable path record")
    return raw


def _validate_source_descriptor(value: object) -> dict:
    if not isinstance(value, dict):
        raise ReceiptRejected("receipt source_descriptor must be an object")
    if value.get("identity_method") not in ("filesystem-uuid", "root-path"):
        raise ReceiptRejected("receipt source_descriptor has an unsupported identity method")
    if not isinstance(value.get("source_key"), str) or not value["source_key"]:
        raise ReceiptRejected("receipt source_descriptor has an invalid source key")
    _require_encoded_record(value.get("root"), "source_descriptor.root")
    filesystem_uuid = value.get("filesystem_uuid")
    if filesystem_uuid is not None and not isinstance(filesystem_uuid, str):
        raise ReceiptRejected("receipt source_descriptor filesystem_uuid must be a string")
    return value


def _validate_effective_config(value: object) -> dict:
    """Validate the recorded configuration's shape without ever using it.

    Recovered configuration is historical data. It is never executed and its
    recorded target never redirects or reselects the audited target.
    """
    if not isinstance(value, dict):
        raise ReceiptRejected("receipt effective_config must be an object")
    target = value.get("target")
    if not isinstance(target, dict) or not isinstance(target.get("kind"), str):
        raise ReceiptRejected("receipt effective_config.target is invalid")
    rules = value.get("rules")
    if not isinstance(rules, dict) or not isinstance(rules.get("exclude_globs"), list):
        raise ReceiptRejected("receipt effective_config.rules is invalid")
    return value


def parse_group_receipt(
    data: bytes,
    *,
    expected_target_uuid: str,
    expected_job_id: str | None = None,
) -> dict:
    """Validate one target receipt completely before it may become evidence."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReceiptRejected("receipt is not valid UTF-8") from exc
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ReceiptRejected(f"receipt is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ReceiptRejected("receipt must be a JSON object")
    if parsed.get("schema") != RECEIPT_SCHEMA:
        raise ReceiptRejected(f"unsupported receipt schema {parsed.get('schema')!r}")
    if parsed.get("version") != RECEIPT_VERSION:
        raise ReceiptRejected(f"unsupported receipt version {parsed.get('version')!r}")
    job_id = _require_canonical_uuid(parsed.get("job_id"), "job_id")
    if expected_job_id is not None and job_id != expected_job_id:
        raise ReceiptRejected("receipt job_id does not match the requested job")
    target_uuid = _require_canonical_uuid(parsed.get("target_uuid"), "target_uuid")
    if target_uuid != expected_target_uuid:
        raise ReceiptRejected(
            "receipt target identity does not match the configured target; "
            "refusing to import foreign evidence"
        )
    group_id = parsed.get("group_id")
    if not isinstance(group_id, str) or not group_id or "\x00" in group_id:
        raise ReceiptRejected("receipt group_id must be a non-empty string")
    _require_timestamp(parsed.get("receipt_created_at"), "receipt_created_at")
    _validate_source_descriptor(parsed.get("source_descriptor"))
    _validate_effective_config(parsed.get("effective_config"))

    members = parsed.get("members")
    if not isinstance(members, list) or not members:
        raise ReceiptRejected("receipt members must be a non-empty list")
    seen_sources: set[bytes] = set()
    seen_destinations: set[bytes] = set()
    for index, member in enumerate(members):
        if not isinstance(member, dict):
            raise ReceiptRejected(f"receipt member {index} must be an object")
        where = f"members[{index}]"
        source_path = _require_encoded_path(member.get("source_path"), f"{where}.source_path")
        destination_path = _require_encoded_path(
            member.get("destination_path"), f"{where}.destination_path"
        )
        if source_path in seen_sources:
            raise ReceiptRejected("receipt contains a duplicate source path")
        if destination_path in seen_destinations:
            raise ReceiptRejected("receipt contains a duplicate destination path")
        seen_sources.add(source_path)
        seen_destinations.add(destination_path)
        _require_size(member.get("size"), f"{where}.size")
        _require_sha256(member.get("sha256"), f"{where}.sha256")
        _require_timestamp(member.get("verified_at"), f"{where}.verified_at")
    return parsed


# ---------------------------------------------------------------------------
# Content index
# ---------------------------------------------------------------------------


def _register_target(
    connection, backend: LocalTargetBackend, target_uuid: str, fs_type: str
) -> None:
    row = connection.execute(
        "SELECT root FROM targets WHERE target_uuid=?", (target_uuid,)
    ).fetchone()
    if row is None:
        connection.execute(
            "INSERT INTO targets VALUES (?, ?, ?, ?)",
            (target_uuid, backend.root, fs_type, _now()),
        )
    elif os.path.realpath(bytes(row[0])) != os.path.realpath(backend.root):
        raise AuditError("target UUID is already registered for a different root")


def index_target(store: StateStore, backend: LocalTargetBackend) -> dict:
    """Enumerate and fully hash archive content into the local content index.

    Archive media are never renamed, modified or deleted. Entries inside the
    internal ``.mdma`` namespace are excluded. Only media and known sidecar
    candidates are indexed; every entry is hashed completely while indexing,
    so the index can only ever contain what the bytes were at index time.
    """
    backend.validate()
    diagnosis = diagnose_local_target(backend.root)
    if not diagnosis.initialized or not diagnosis.target_uuid:
        raise AuditError("target is not initialized; run init-target before indexing")
    target_uuid = diagnosis.target_uuid
    indexed_at = _now()

    counts = {"media": 0, "sidecar": 0}
    unstable: list[str] = []
    unreadable: list[str] = []
    unsupported: list[str] = []
    rows: list[tuple[str, int, bytes, str]] = []

    def walk(relative: bytes) -> None:
        for name in backend.list_entries(relative):
            child = os.path.join(relative, name) if relative else name
            if child == INTERNAL_NAMESPACE or child.startswith(INTERNAL_NAMESPACE + b"/"):
                continue
            try:
                entry = backend.stat_entry(child)
            except TargetError as exc:
                unreadable.append(f"{_display(child)}: {exc}")
                continue
            if entry is None:
                unstable.append(f"{_display(child)}: vanished while indexing")
                continue
            if stat.S_ISDIR(entry.st_mode):
                walk(child)
                continue
            filename = name.decode("utf-8", "surrogateescape")
            media = lookup_media(filename)
            if media is None and is_sidecar_extension(filename) is None:
                unsupported.append(_display(child))
                continue
            if not stat.S_ISREG(entry.st_mode):
                unsupported.append(_display(child))
                continue
            try:
                digest, size, _before, _after = backend.hash(child)
            except TargetIntegrityError as exc:
                unstable.append(f"{_display(child)}: {exc}")
                continue
            except TargetError as exc:
                unreadable.append(f"{_display(child)}: {exc}")
                continue
            counts["media" if media is not None else "sidecar"] += 1
            rows.append((digest, size, child, indexed_at))

    walk(b"")

    with store.transaction() as connection:
        _register_target(connection, backend, target_uuid, diagnosis.filesystem_type)
        connection.execute("DELETE FROM content_index WHERE target_uuid=?", (target_uuid,))
        connection.executemany(
            """
            INSERT INTO content_index (target_uuid, sha256, size, path, indexed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [(target_uuid, *row) for row in rows],
        )
    return {
        "schema": INDEX_SCHEMA,
        "version": 1,
        "target_uuid": target_uuid,
        "indexed_at": indexed_at,
        "counts": {
            "media": counts["media"],
            "sidecar": counts["sidecar"],
            "indexed": counts["media"] + counts["sidecar"],
        },
        "unstable": unstable,
        "unreadable": unreadable,
        "unsupported": unsupported,
        "namespace_excluded": _display(INTERNAL_NAMESPACE),
    }


def index_candidates(
    store: StateStore, target_uuid: str, sha256: str, size: int
) -> list[bytes]:
    """Ordered index candidates for one content key; candidates, never evidence."""
    connection = store.connect()
    try:
        rows = connection.execute(
            """
            SELECT path FROM content_index
            WHERE target_uuid=? AND sha256=? AND size=?
            ORDER BY path
            """,
            (target_uuid, sha256, size),
        ).fetchall()
    finally:
        connection.close()
    return [bytes(row[0]) for row in rows]


# ---------------------------------------------------------------------------
# Receipt recovery
# ---------------------------------------------------------------------------


@dataclass
class RecoveryReport:
    recovered_receipts: int = 0
    rejections: list[str] = field(default_factory=list)
    job_ids: set[str] = field(default_factory=set)
    rejected_jobs: set[str] = field(default_factory=set)
    # (receipt_path, job_id or None, detail) for durably recorded rejections
    # and every receipt path that parsed successfully in this scan.
    rejection_records: list[tuple[bytes, str | None, str]] = field(default_factory=list)
    parsed_paths: list[bytes] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "recovered_receipts": self.recovered_receipts,
            "rejections": list(self.rejections),
            "job_ids": sorted(self.job_ids),
            "rejected_jobs": sorted(self.rejected_jobs),
            "parsed_receipts": len(self.parsed_paths),
        }


def _job_of_receipt_path(receipt_path: bytes) -> str | None:
    """Attribute a target receipt path to its canonical job UUID, if any."""
    parts = receipt_path.split(b"/")
    if len(parts) < 4 or parts[0] != INTERNAL_NAMESPACE or parts[1] != b"receipts":
        return None
    try:
        candidate = parts[2].decode("ascii")
        if str(uuid.UUID(candidate)) != candidate:
            return None
    except (ValueError, UnicodeDecodeError):
        return None
    return candidate


def _synthetic_plan(receipt: dict) -> str:
    """Minimal loadable plan marking a recovered (not re-runnable) job.

    The incomplete inventory flag keeps any resume attempt explicitly
    incomplete; recovered jobs exist for audit evidence, not re-import.
    """
    payload = {
        "schema": PLAN_SCHEMA,
        "version": PLAN_VERSION,
        "effective_configuration": receipt["effective_config"],
        "source": receipt["source_descriptor"],
        "inventory_complete": False,
        "inventory": [],
        "groups": [],
        "mappings": [],
        "issues": [],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _receipt_digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _recover_one_receipt(
    connection,
    receipt_path: bytes,
    receipt: dict,
    data: bytes,
    backend: LocalTargetBackend,
    target_uuid: str,
    fs_type: str,
) -> bool:
    """Import one validated receipt transactionally; True when newly stored."""
    job_id = receipt["job_id"]
    group_id = receipt["group_id"]
    existing = connection.execute(
        "SELECT 1 FROM receipts WHERE receipt_path=?", (receipt_path,)
    ).fetchone()
    if existing is not None:
        return False
    _register_target(connection, backend, target_uuid, fs_type)
    job = connection.execute(
        "SELECT status FROM jobs WHERE job_id=?", (job_id,)
    ).fetchone()
    if job is None:
        connection.execute(
            """
            INSERT INTO jobs(job_id, target_uuid, source_descriptor, saved_plan,
                             effective_config, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'recovered', ?, ?)
            """,
            (
                job_id,
                target_uuid,
                json.dumps(
                    receipt["source_descriptor"], ensure_ascii=False, separators=(",", ":")
                ),
                _synthetic_plan(receipt),
                json.dumps(
                    receipt["effective_config"], ensure_ascii=False, separators=(",", ":")
                ),
                receipt["receipt_created_at"],
                _now(),
            ),
        )
    group = connection.execute(
        "SELECT state FROM groups WHERE job_id=? AND group_id=?", (job_id, group_id)
    ).fetchone()
    if group is None:
        connection.execute(
            "INSERT INTO groups(job_id, group_id, state, receipt_path) "
            "VALUES (?, ?, 'recovered', ?)",
            (job_id, group_id, receipt_path),
        )
    for member in receipt["members"]:
        connection.execute(
            """
            INSERT OR IGNORE INTO inventory_entries(job_id, source_path,
                destination_path, group_id, state, source_sha256, size, verified_at)
            VALUES (?, ?, ?, ?, 'recovered', ?, ?, ?)
            """,
            (
                job_id,
                decode_path(member["source_path"]),
                decode_path(member["destination_path"]),
                group_id,
                member["sha256"],
                member["size"],
                member["verified_at"],
            ),
        )
    connection.execute(
        """
        INSERT OR IGNORE INTO receipts
            (receipt_path, job_id, group_id, target_uuid, sha256, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_path,
            job_id,
            group_id,
            target_uuid,
            _receipt_digest(data),
            receipt["receipt_created_at"],
        ),
    )
    return True


def recover_receipts(
    store: StateStore,
    backend: LocalTargetBackend,
    target_uuid: str,
    *,
    job_id: str | None = None,
    source_keys: set[str] | None = None,
) -> RecoveryReport:
    """Scan, validate and transactionally import supported target receipts.

    Receipts are always historical candidates: recovery never marks anything
    currently verified and never executes recorded configuration. Open
    rejections are recorded durably in the local journal and only lifted when
    the same receipt path parses successfully again — removing a damaged
    receipt never restores the missing mapping.
    """
    report = RecoveryReport()
    diagnosis = diagnose_local_target(backend.root)
    if not diagnosis.initialized or diagnosis.target_uuid != target_uuid:
        raise AuditError("target identity does not match the receipts being recovered")

    for receipt_path in backend.receipt_paths(job_id):
        try:
            data = backend.read_receipt(receipt_path)
            receipt = parse_group_receipt(
                data, expected_target_uuid=target_uuid, expected_job_id=job_id
            )
        except (ReceiptRejected, TargetError, OSError) as exc:
            detail = f"{_display(receipt_path)}: {exc}"
            report.rejections.append(detail)
            rejected_job = _job_of_receipt_path(receipt_path)
            report.rejection_records.append((receipt_path, rejected_job, detail))
            if rejected_job is not None:
                report.rejected_jobs.add(rejected_job)
            continue
        # The receipt file itself is valid again; a source-key filter only
        # decides whether its mappings are imported here.
        report.parsed_paths.append(receipt_path)
        if source_keys is not None:
            descriptor = receipt.get("source_descriptor")
            if (
                not isinstance(descriptor, dict)
                or descriptor.get("source_key") not in source_keys
            ):
                continue
        with store.transaction() as connection:
            if _recover_one_receipt(
                connection, receipt_path, receipt, data, backend, target_uuid,
                diagnosis.filesystem_type,
            ):
                report.recovered_receipts += 1
        report.job_ids.add(receipt["job_id"])

    # Persist recovery incompleteness in the shared path so every caller
    # (explicit verify --recover-state and the automatic recovery inside
    # eligible) records it: a partially recovered job must never resurface
    # as fully observed evidence on a later call. The restriction is lifted
    # only when no open rejection remains for the job — that is, when every
    # previously rejected receipt has been restored AND its mappings are
    # confirmed present in local state. A receipt that merely parses again
    # while a source-key filter skips importing it never lifts its rejection.
    with store.transaction() as connection:
        for rejected_path, rejected_job, detail in report.rejection_records:
            if rejected_job is None:
                continue
            known = connection.execute(
                "SELECT 1 FROM jobs WHERE job_id=?", (rejected_job,)
            ).fetchone()
            if known is None:
                continue
            connection.execute(
                """
                INSERT INTO recovery_rejections (receipt_path, job_id, rejected_at, detail)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(receipt_path) DO UPDATE SET
                    rejected_at=excluded.rejected_at, detail=excluded.detail
                """,
                (rejected_path, rejected_job, _now(), detail),
            )
        for parsed_path in report.parsed_paths:
            # A rejection is lifted only once this receipt's mappings are
            # confirmed present in local state: either this scan imported
            # them or an earlier recovery already recorded them.
            present = connection.execute(
                "SELECT 1 FROM receipts WHERE receipt_path=?", (parsed_path,)
            ).fetchone()
            if present is None:
                continue
            connection.execute(
                "DELETE FROM recovery_rejections WHERE receipt_path=?",
                (parsed_path,),
            )
        for touched_job in sorted(report.job_ids | report.rejected_jobs):
            open_rejections = connection.execute(
                "SELECT count(*) FROM recovery_rejections WHERE job_id=?",
                (touched_job,),
            ).fetchone()[0]
            if open_rejections:
                connection.execute(
                    "UPDATE jobs SET status='recovered-incomplete', updated_at=? "
                    "WHERE job_id=? AND status='recovered'",
                    (_now(), touched_job),
                )
            else:
                connection.execute(
                    "UPDATE jobs SET status='recovered', updated_at=? "
                    "WHERE job_id=? AND status='recovered-incomplete'",
                    (_now(), touched_job),
                )
    return report


def latest_observations(store: StateStore, job_id: str) -> dict[bytes, dict]:
    """Latest audit observation per destination path for one job."""
    connection = store.connect()
    try:
        rows = connection.execute(
            "SELECT observed_at, detail FROM audit_observations "
            "WHERE job_id=? ORDER BY observation_id",
            (job_id,),
        ).fetchall()
    finally:
        connection.close()
    latest: dict[bytes, tuple[str, dict]] = {}
    for observed_at, detail in rows:
        try:
            payload = json.loads(detail)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict) or not isinstance(
            payload.get("destination_path"), dict
        ):
            continue
        try:
            destination = decode_path(payload["destination_path"])
        except Exception:
            continue
        current = latest.get(destination)
        if current is None or observed_at >= current[0]:
            latest[destination] = (observed_at, payload)
    return {path: payload for path, (_at, payload) in latest.items()}


# ---------------------------------------------------------------------------
# Current job audit
# ---------------------------------------------------------------------------


@dataclass
class FileObservation:
    source_rel: bytes
    destination_rel: bytes
    group_id: str
    status: str
    expected_sha256: str
    expected_size: int
    observed_sha256: str | None = None
    observed_size: int | None = None
    detail: str | None = None

    def to_json(self) -> dict:
        observed = None
        if self.observed_sha256 is not None:
            observed = {"sha256": self.observed_sha256, "size": self.observed_size}
        return {
            "source_path": encode_path(self.source_rel),
            "destination_path": encode_path(self.destination_rel),
            "group_id": self.group_id,
            "status": self.status,
            "expected": {"sha256": self.expected_sha256, "size": self.expected_size},
            "observed": observed,
            "detail": self.detail,
        }


@dataclass
class VerifyResult:
    job_id: str
    target_uuid: str
    checked_at: str
    recovered: bool
    observations: list[FileObservation] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    recover_rejections: list[str] = field(default_factory=list)

    @property
    def current(self) -> bool:
        # A partial recovery (rejected receipts) never supports an
        # unrestricted current-success statement: evidence that could not
        # be recovered was never observed.
        return (
            not self.recover_rejections
            and all(o.status == AUDIT_VERIFIED for o in self.observations)
        )

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for observation in self.observations:
            counts[observation.status] = counts.get(observation.status, 0) + 1
        return counts

    def to_json(self) -> dict:
        return {
            "schema": VERIFY_SCHEMA,
            "version": 1,
            "job_id": self.job_id,
            "target_uuid": self.target_uuid,
            "checked_at": self.checked_at,
            "recovered": self.recovered,
            "historical": False,
            "current": self.current,
            "recover_rejections": list(self.recover_rejections),
            "counts": self.counts(),
            "files": [o.to_json() for o in self.observations],
            "issues": list(self.issues),
        }


def _observe_entry(
    backend: LocalTargetBackend,
    source_rel: bytes,
    destination_rel: bytes,
    group_id: str,
    expected_sha256: str,
    expected_size: int,
) -> FileObservation:
    """Read one complete destination file now and classify the observation."""
    observation = FileObservation(
        source_rel=source_rel,
        destination_rel=destination_rel,
        group_id=group_id,
        status=AUDIT_VERIFIED,
        expected_sha256=expected_sha256,
        expected_size=expected_size,
    )
    try:
        entry = backend.stat_entry(destination_rel)
        if entry is None:
            observation.status = AUDIT_MISSING
            observation.detail = "recorded destination is absent from the target"
            return observation
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISREG(entry.st_mode):
            observation.status = AUDIT_REPLACED
            observation.detail = "recorded destination is no longer a regular file"
            return observation
        backend.sync_existing(destination_rel)
        digest, size, _before, _after = backend.hash(destination_rel)
    except TargetIntegrityError as exc:
        observation.status = AUDIT_UNSTABLE
        observation.detail = str(exc)
        return observation
    except (TargetError, OSError) as exc:
        observation.status = AUDIT_UNREADABLE
        observation.detail = str(exc)
        return observation
    observation.observed_sha256 = digest
    observation.observed_size = size
    if size != expected_size:
        observation.status = AUDIT_REPLACED
        observation.detail = "destination size differs from the recorded evidence"
    elif digest != expected_sha256:
        observation.status = AUDIT_CORRUPTED
        observation.detail = "destination bytes differ from the recorded full hash"
    return observation


def verify_job(
    store: StateStore,
    backend: LocalTargetBackend,
    job_id: str,
    *,
    recover_state: bool = False,
) -> VerifyResult:
    """Audit one job's current target bytes against recorded evidence.

    Historical receipts are never rewritten; failures invalidate the current
    confirmation through fresh observations only.
    """
    try:
        if str(uuid.UUID(job_id)) != job_id:
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise AuditError("job identifier must be a canonical UUID") from exc

    backend.validate()
    diagnosis = diagnose_local_target(backend.root)
    if not diagnosis.initialized or not diagnosis.target_uuid:
        raise AuditError("target is not initialized; run init-target before verifying")

    connection = store.connect()
    try:
        row = connection.execute(
            """
            SELECT j.target_uuid, j.status, t.root FROM jobs AS j
            JOIN targets AS t ON t.target_uuid=j.target_uuid
            WHERE j.job_id=?
            """,
            (job_id,),
        ).fetchone()
    finally:
        connection.close()

    recovered = False
    recover_rejections: list[str] = []
    if recover_state:
        # Re-validate the target receipts on every explicit recovery
        # request: a damaged receipt must not become invisible just because
        # the job already exists locally again.
        report = recover_receipts(store, backend, diagnosis.target_uuid, job_id=job_id)
        recover_rejections = list(report.rejections)
        if row is None:
            recovered = True
            if report.job_ids != {job_id} or report.recovered_receipts < 1:
                detail = "".join(f"; {item}" for item in report.rejections[:5])
                raise AuditError(
                    f"no supported receipt for job {job_id!r} exists on the target; "
                    f"state was not recovered{detail}"
                )
            connection = store.connect()
            try:
                row = connection.execute(
                    """
                    SELECT j.target_uuid, j.status, t.root FROM jobs AS j
                    JOIN targets AS t ON t.target_uuid=j.target_uuid
                    WHERE j.job_id=?
                    """,
                    (job_id,),
                ).fetchone()
            finally:
                connection.close()
            if row is None:
                raise AuditError(
                    f"recovery did not produce a usable mapping for job {job_id!r}"
                )
    elif row is None:
        raise AuditError(
            f"job {job_id!r} was not found locally; rerun with --recover-state "
            f"to rebuild mappings from target receipts"
        )
    elif row[1] == "recovered-incomplete":
        recover_rejections.append(
            "local state was recovered only partially; rerun with --recover-state "
            "to re-check the remaining receipts"
        )

    target_uuid, _job_status, registered_root = row
    if target_uuid != diagnosis.target_uuid:
        raise AuditError(
            "configured path refers to a different target identity; rejecting the mapping"
        )
    del registered_root  # recorded root-relative mappings resolve on the configured target

    # Durably recorded, still-open rejections keep the result restricted even
    # when the current scan produced no new rejection — for example when the
    # damaged receipt was removed from the target instead of restored.
    connection = store.connect()
    try:
        open_rows = connection.execute(
            "SELECT detail FROM recovery_rejections WHERE job_id=? ORDER BY receipt_path",
            (job_id,),
        ).fetchall()
    finally:
        connection.close()
    for (detail,) in open_rows:
        if str(detail) not in recover_rejections:
            recover_rejections.append(str(detail))

    connection = store.connect()
    try:
        entries = connection.execute(
            """
            SELECT source_path, destination_path, group_id, source_sha256, size
            FROM inventory_entries
            WHERE job_id=? AND destination_path IS NOT NULL
              AND source_sha256 IS NOT NULL AND size IS NOT NULL
              AND group_id IS NOT NULL
            ORDER BY group_id, source_path
            """,
            (job_id,),
        ).fetchall()
    finally:
        connection.close()

    checked_at = _now()
    observations: list[FileObservation] = []
    issues: list[str] = []
    for source_rel, destination_rel, group_id, expected_sha256, expected_size in entries:
        observation = _observe_entry(
            backend,
            bytes(source_rel),
            bytes(destination_rel),
            str(group_id),
            str(expected_sha256),
            int(expected_size),
        )
        observations.append(observation)
        if observation.status != AUDIT_VERIFIED:
            issues.append(
                f"{_display(bytes(source_rel))}: {observation.status}: "
                f"{observation.detail}"
            )
    issues.extend(
        f"receipt recovery rejected: {item}" for item in recover_rejections
    )

    _write_observations(store, job_id, checked_at, observations)
    return VerifyResult(
        job_id=job_id,
        target_uuid=target_uuid,
        checked_at=checked_at,
        recovered=recovered,
        observations=observations,
        issues=issues,
        recover_rejections=recover_rejections,
    )


def _write_observations(
    store: StateStore,
    job_id: str,
    checked_at: str,
    observations: list[FileObservation],
) -> None:
    with store.transaction() as connection:
        known = connection.execute(
            "SELECT 1 FROM jobs WHERE job_id=?", (job_id,)
        ).fetchone()
        if known is None:
            raise AuditError(f"job {job_id!r} vanished while verifying")
        for observation in observations:
            payload = {
                "schema": OBSERVATION_SCHEMA,
                "version": 1,
                "job_id": job_id,
                "checked_at": checked_at,
                "source_path": encode_path(observation.source_rel),
                "destination_path": encode_path(observation.destination_rel),
                "group_id": observation.group_id,
                "status": observation.status,
                "expected": {
                    "sha256": observation.expected_sha256,
                    "size": observation.expected_size,
                },
                "observed": (
                    {"sha256": observation.observed_sha256, "size": observation.observed_size}
                    if observation.observed_sha256 is not None
                    else None
                ),
                "detail": observation.detail,
            }
            connection.execute(
                """
                INSERT INTO audit_observations (job_id, observed_at, detail)
                VALUES (?, ?, ?)
                """,
                (
                    job_id,
                    checked_at,
                    json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
                ),
            )


# ---------------------------------------------------------------------------
# Fresh per-source deletion eligibility
# ---------------------------------------------------------------------------


@dataclass
class MemberOutcome:
    source_rel: bytes
    group_id: str
    status: str  # eligible | ineligible
    reasons: list[str] = field(default_factory=list)
    sha256: str | None = None
    size: int | None = None
    target_path: bytes | None = None
    evidence_job_id: str | None = None
    evidence_group_id: str | None = None
    prior_observation: str | None = None

    def to_json(self) -> dict:
        return {
            "source_path": encode_path(self.source_rel),
            "group_id": self.group_id,
            "status": self.status,
            "reasons": list(self.reasons),
            "sha256": self.sha256,
            "size": self.size,
            "target_path": encode_path(self.target_path) if self.target_path else None,
            "evidence": (
                {"job_id": self.evidence_job_id, "group_id": self.evidence_group_id}
                if self.evidence_job_id
                else None
            ),
            "prior_failed_observation": self.prior_observation,
        }


def _receipt_backed_entries(
    connection, target_uuid: str
) -> list[tuple[str, str, bytes, bytes, str, int]]:
    return [
        (str(job_id), str(group_id), bytes(source_path), bytes(destination_path),
         str(sha256), int(size))
        for job_id, group_id, source_path, destination_path, sha256, size in connection.execute(
            """
            SELECT e.job_id, e.group_id, e.source_path, e.destination_path,
                   e.source_sha256, e.size
            FROM inventory_entries AS e
            JOIN groups AS g ON g.job_id=e.job_id AND g.group_id=e.group_id
            JOIN jobs AS j ON j.job_id=e.job_id
            WHERE j.target_uuid=? AND e.destination_path IS NOT NULL
              AND e.source_sha256 IS NOT NULL AND e.size IS NOT NULL
              AND g.state IN ('confirmed', 'recovered')
              AND e.state IN ('confirmed', 'recovered')
            ORDER BY e.job_id, e.group_id, e.source_path
            """,
            (target_uuid,),
        ).fetchall()
    ]


def _final_inventory(
    source_root: bytes, exclude_globs: list[str]
) -> tuple[set[bytes], set[bytes], list[tuple[bytes, str]], bool]:
    """Lightweight current inventory mirroring the import's final check.

    Returns selected paths, all regular-file paths, per-entry unresolved
    classifications and inventory completeness. Classification is
    registry-based (no metadata probing), exactly like the final
    reconciliation an import performs before claiming coverage.
    """
    inventory = scan_tree(source_root, exclude_globs)
    files = {
        entry.rel_path: None for entry in inventory.entries if entry.classification == "file"
    }
    classifications = classify_files(files)
    selected = {
        rel
        for rel, refined in classifications.items()
        if refined.classification in ("media", "sidecar")
    }
    unresolved: list[tuple[bytes, str]] = []
    for entry in inventory.entries:
        refined = classifications.get(entry.rel_path)
        classification = (
            refined.classification if refined is not None else entry.classification
        )
        if classification not in ("media", "sidecar"):
            unresolved.append((entry.rel_path, classification))
    return selected, set(files), unresolved, inventory.complete


def eligible_source(
    store: StateStore,
    backend: LocalTargetBackend,
    source_root: bytes,
    cfg: EffectiveConfig,
) -> dict:
    """Compare current source and target bytes and report deletion eligibility.

    Every statement is an observation at ``checked_at``; nothing is deleted
    and no historical receipt, index entry or earlier success is presented
    as a current guarantee. Index content is deliberately not consulted:
    only durable import receipts paired with fresh verification count.
    """
    backend.validate()
    diagnosis = diagnose_local_target(backend.root)
    if not diagnosis.initialized or not diagnosis.target_uuid:
        raise AuditError("target is not initialized; run init-target before auditing")
    target_uuid = diagnosis.target_uuid

    plan = plan_import(source_root, cfg)
    checked_at = _now()

    unresolved = [
        {
            "source_path": encode_path(entry.rel_path),
            "classification": entry.classification,
        }
        for entry in plan.entries
        if entry.classification not in ("media", "sidecar")
    ]

    groups: dict[str, list] = {}
    for mapping in plan.mappings:
        groups.setdefault(mapping.group_key or "", []).append(mapping)

    source_keys = {plan.source.source_key}
    # Load receipt mappings that are missing locally. The scan is idempotent:
    # receipts already imported are skipped, relevant missing ones are
    # validated completely and recovered as historical candidates only.
    recovery = recover_receipts(store, backend, target_uuid, source_keys=source_keys)
    recover_rejections = list(recovery.rejections)

    entries_by_group: dict[tuple[str, str], list[tuple[bytes, bytes, str, int]]] = {}
    connection = store.connect()
    try:
        for job_id, group_id, source_path, destination_path, sha256, size in (
            _receipt_backed_entries(connection, target_uuid)
        ):
            entries_by_group.setdefault((job_id, group_id), []).append(
                (source_path, destination_path, sha256, size)
            )
    finally:
        connection.close()

    observations_by_job: dict[str, dict[bytes, dict]] = {}

    group_results: list[dict] = []
    for group_key in sorted(groups):
        mappings = sorted(groups[group_key], key=lambda mapping: mapping.source_rel)
        snapshots: dict[bytes, object] = {}
        blocked: dict[bytes, list[str]] = {}
        for mapping in mappings:
            source_path = os.path.join(source_root, mapping.source_rel)
            try:
                snapshots[mapping.source_rel] = hash_source(source_path)
            except (OSError, SourceChangedError) as exc:
                blocked[mapping.source_rel] = [f"source cannot be read completely now: {exc}"]

        # A group is covered only when one durable receipt covers every
        # current member and each member's target copy passes fresh
        # verification right now. An index hit is never consulted here, and
        # a stale or failed candidate is reported instead of trusted.
        covered_by: dict[bytes, tuple[str, str, bytes]] = {}
        candidate_notes: dict[bytes, list[str]] = {}
        current_paths = {mapping.source_rel for mapping in mappings}
        for (evidence_job, evidence_group), members in sorted(entries_by_group.items()):
            if blocked:
                break
            # The evidence must cover exactly the current group. A changed
            # group (additional or detached sidecars, missing members)
            # requires a new import receipt and never inherits the old one.
            evidence_paths = {src for src, _dest, _sha, _size in members}
            if evidence_paths != current_paths:
                continue
            matched: dict[bytes, bytes] = {}
            failed: dict[bytes, list[str]] = {}
            for mapping in mappings:
                rel = mapping.source_rel
                snapshot = snapshots[rel]
                # A receipt member matches only when it records this exact
                # source path with this exact content. A changed source path
                # or changed content never inherits the old mapping.
                candidates = [
                    destination_path
                    for src, destination_path, evidence_sha, evidence_size in members
                    if src == rel
                    and evidence_sha == snapshot.sha256
                    and evidence_size == snapshot.size
                ]
                if not candidates:
                    failed[rel] = [
                        "evidence group has no member with the current source bytes"
                    ]
                    continue
                member_target: bytes | None = None
                member_reasons: list[str] = []
                for destination_path in candidates:
                    try:
                        verify_existing_candidate(
                            backend, os.path.join(source_root, rel), destination_path
                        )
                    except DestinationConflictError:
                        member_reasons.append(
                            f"receipt candidate {_display(destination_path)} does not "
                            f"match the current source bytes"
                        )
                        continue
                    except (
                        TargetError,
                        OSError,
                        VerificationError,
                        SourceChangedError,
                    ) as exc:
                        member_reasons.append(
                            f"receipt candidate {_display(destination_path)} failed "
                            f"current verification: {exc}"
                        )
                        continue
                    member_target = destination_path
                    break
                if member_target is None:
                    failed[rel] = member_reasons
                else:
                    matched[rel] = member_target
            for rel, notes in failed.items():
                candidate_notes.setdefault(rel, []).extend(notes)
            if not failed and len(matched) == len(mappings):
                covered_by = {
                    rel: (evidence_job, evidence_group, destination)
                    for rel, destination in matched.items()
                }
                break

        group_results.append(
            {
                "group_key": group_key,
                "mappings": mappings,
                "snapshots": snapshots,
                "blocked": blocked,
                "covered_by": covered_by,
                "candidate_notes": candidate_notes,
            }
        )

    # Before any group is approved, re-read every member and re-derive the
    # group membership: a source or grouping change during the audit
    # invalidates the whole group instead of approving stale evidence.
    fresh_plan = None
    for result_item in group_results:
        if not result_item["covered_by"]:
            continue
        group_reasons: list[str] = []
        for mapping in result_item["mappings"]:
            rel = mapping.source_rel
            try:
                current_snapshot = hash_source(os.path.join(source_root, rel))
            except (OSError, SourceChangedError) as exc:
                group_reasons.append(
                    f"{_display(rel)}: source could not be re-read for the "
                    f"stability re-check: {exc}"
                )
                continue
            if current_snapshot != result_item["snapshots"].get(rel):
                group_reasons.append(
                    f"{_display(rel)}: source changed while the audit was running"
                )
        if fresh_plan is None:
            fresh_plan = plan_import(source_root, cfg)
        audit_members = {mapping.source_rel for mapping in result_item["mappings"]}
        fresh_members = {
            mapping.source_rel
            for mapping in fresh_plan.mappings
            if (mapping.group_key or "") == result_item["group_key"]
        }
        if fresh_members != audit_members:
            group_reasons.append("group membership changed while the audit was running")
        if group_reasons:
            result_item["covered_by"] = {}
            for mapping in result_item["mappings"]:
                result_item["candidate_notes"].setdefault(mapping.source_rel, []).extend(
                    group_reasons
                )

    outcomes: list[MemberOutcome] = []
    for result_item in group_results:
        group_key = result_item["group_key"]
        mappings = result_item["mappings"]
        snapshots = result_item["snapshots"]
        blocked = result_item["blocked"]
        candidate_notes = result_item["candidate_notes"]
        covered_by = result_item["covered_by"]
        for mapping in mappings:
            rel = mapping.source_rel
            snapshot = snapshots.get(rel)
            if rel in covered_by:
                evidence_job, evidence_group, destination = covered_by[rel]
                prior = None
                job_observations = observations_by_job.get(evidence_job)
                if job_observations is None:
                    job_observations = latest_observations(store, evidence_job)
                    observations_by_job[evidence_job] = job_observations
                previous = job_observations.get(destination)
                if previous is not None and previous.get("status") in _FAILED_AUDIT_STATUSES:
                    prior = (
                        f"latest audit observation at {previous.get('checked_at')} "
                        f"reported {previous.get('status')}"
                    )
                outcomes.append(
                    MemberOutcome(
                        source_rel=rel,
                        group_id=group_key,
                        status="eligible",
                        sha256=snapshot.sha256,
                        size=snapshot.size,
                        target_path=destination,
                        evidence_job_id=evidence_job,
                        evidence_group_id=evidence_group,
                        prior_observation=prior,
                    )
                )
                continue
            outcome = MemberOutcome(
                source_rel=rel,
                group_id=group_key,
                status="ineligible",
                reasons=list(blocked.get(rel, [])) or list(candidate_notes.get(rel, [])),
                sha256=snapshot.sha256 if snapshot is not None else None,
                size=snapshot.size if snapshot is not None else None,
            )
            if not outcome.reasons:
                outcome.reasons.append(
                    "no durable import receipt covers this group with fresh verification"
                )
            outcomes.append(outcome)

    # Final lightweight inventory: the whole-card claim and the unresolved
    # list must reflect the source as it stands at the END of the audit, not
    # as it stood when the audit began.
    audited_selected = {mapping.source_rel for mapping in plan.mappings}
    final_selected, final_all_paths, final_unresolved, final_complete = _final_inventory(
        source_root,
        plan.effective_configuration.get("rules", {}).get("exclude_globs", []),
    )
    new_selected = final_selected - audited_selected
    missing_selected = audited_selected - final_all_paths
    initial_paths = audited_selected | {
        decode_path(entry["source_path"]) for entry in unresolved
    }
    final_paths = final_selected | {rel for rel, _classification in final_unresolved}
    inventory_changed = bool(
        new_selected
        or missing_selected
        or final_paths != initial_paths
        or not final_complete
        or not plan.complete
    )
    unresolved_by_path = {
        decode_path(entry["source_path"]): entry for entry in unresolved
    }
    for rel, classification in final_unresolved:
        unresolved_by_path.setdefault(
            rel, {"source_path": encode_path(rel), "classification": classification}
        )

    eligible_outcomes = [o for o in outcomes if o.status == "eligible"]
    all_selected_eligible = bool(outcomes) and all(o.status == "eligible" for o in outcomes)
    # Rejected receipts leave evidence unobserved: no unrestricted whole-card
    # claim while the recovery report contains rejections.
    whole_card = (
        all_selected_eligible
        and not unresolved_by_path
        and not recover_rejections
        and not inventory_changed
        and final_complete
    )
    group_summary: dict[str, dict] = {}
    for key in sorted(groups):
        members = [o for o in outcomes if o.group_id == key]
        group_summary[key] = {
            "status": "eligible" if members and all(o.status == "eligible" for o in members)
            else "blocked",
            "members": [o.to_json() for o in members],
        }
    return {
        "schema": ELIGIBILITY_SCHEMA,
        "version": 1,
        "source": {
            "root": encode_path(os.path.realpath(source_root)),
            "source_key": plan.source.source_key,
        },
        "target_uuid": target_uuid,
        "checked_at": checked_at,
        "historical": False,
        "eligible": [o.to_json() for o in eligible_outcomes],
        "ineligible": [o.to_json() for o in outcomes if o.status == "ineligible"],
        "unresolved": list(unresolved_by_path.values()),
        "recover_rejections": recover_rejections,
        "inventory_changed_during_audit": inventory_changed,
        "groups": group_summary,
        "whole_card_covered": whole_card,
    }
