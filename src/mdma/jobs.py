"""Persistent local import jobs and restart reconciliation."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from mdma import barriers
from mdma.backend_errors import classify_backend_error
from mdma.config import EffectiveConfig, Target
from mdma.grouping import classify_files
from mdma.inventory import scan_tree
from mdma.models import ImportPlan, Mapping
from mdma.nfs_worker import NfsWorkerPendingError
from mdma.planner import build_source_descriptor, plan_import
from mdma.receipts import confirm_group
from mdma.source_claim import SourceClaim, source_claim_scope
from mdma.sourceio import SourceChangedError, check_source_guard, guarded_source, hash_source
from mdma.ssh_target import diagnose_backend
from mdma.state import StateError, StateStore
from mdma.targets import TargetBackend, TargetError, TargetIntegrityError
from mdma.transfer import (
    DestinationConflictError,
    VerificationError,
    copy_verified_file,
    verify_existing_candidate,
)


def _index_adoption_candidates(
    store: StateStore,
    target_uuid: str,
    entry_sha256: str | None,
    entry_size: int | None,
    reserved: set[bytes],
    adopted: set[bytes],
) -> list[bytes]:
    """Ordered index candidates for one content key; never evidence itself.

    The planned destination, destinations reserved by other mappings and
    paths already adopted in this run are excluded so two members can never
    claim the same archive file.
    """
    if not entry_sha256 or entry_size is None:
        return []
    from mdma.audit import index_candidates

    return [
        path
        for path in index_candidates(store, target_uuid, entry_sha256, entry_size)
        if path not in reserved and path not in adopted
    ]


def _adopt_index_candidate(
    store: StateStore,
    plan: ImportPlan,
    job_id: str,
    mapping: Mapping,
    candidate: bytes,
) -> None:
    """Adopt a freshly verified archive file under its existing name."""
    planned = mapping.dest_rel
    mapping.dest_rel = candidate
    mapping.status = "adopted-index-candidate"
    saved_plan = plan.to_json_bytes().decode("utf-8")
    with store.transaction() as connection:
        connection.execute(
            """
            UPDATE inventory_entries SET destination_path=?
            WHERE job_id=? AND source_path=?
            """,
            (candidate, job_id, mapping.source_rel),
        )
        connection.execute(
            """
            UPDATE transfers SET destination_path=?
            WHERE job_id=? AND source_path=? AND destination_path=?
            """,
            (candidate, job_id, mapping.source_rel, planned),
        )
        connection.execute(
            "UPDATE jobs SET saved_plan=?, updated_at=? WHERE job_id=?",
            (saved_plan, _now(), job_id),
        )


class JobError(StateError):
    """A local import job cannot be created or resumed safely."""


_RETRY_DELAYS = (2, 5, 15)
_RETRYABLE_ERRNOS = {
    errno.EINTR,
    errno.EAGAIN,
    errno.EBUSY,
    errno.ETIMEDOUT,
}
if hasattr(errno, "ESTALE"):
    _RETRYABLE_ERRNOS.add(errno.ESTALE)


def _is_retryable(exc: Exception) -> bool:
    return (
        isinstance(exc, OSError)
        and not isinstance(exc, (SourceChangedError, VerificationError, TargetIntegrityError))
        and exc.errno in _RETRYABLE_ERRNOS
    )


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _group_id(mapping: Mapping) -> str:
    if mapping.group_key is not None:
        return mapping.group_key
    digest = hashlib.sha256(mapping.source_rel).hexdigest()[:24]
    return "standalone-" + digest


@dataclass
class JobResult:
    job_id: str
    status: str
    selected_media_confirmed: int
    selected_media_total: int
    confirmed_groups: int
    total_groups: int
    whole_card_covered: bool
    last_verified_at: str | None
    issues: list[str] = field(default_factory=list)
    progress_events: list[dict] = field(default_factory=list)
    backend_errors: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "schema": "mdma.import-result",
            "version": 1,
            "job_id": self.job_id,
            "status": self.status,
            "selected_media": {
                "confirmed": self.selected_media_confirmed,
                "total": self.selected_media_total,
            },
            "groups": {"confirmed": self.confirmed_groups, "total": self.total_groups},
            "whole_card_covered": self.whole_card_covered,
            "backup_coverage": {
                "status": "historical_import_result",
                "selected_media_confirmed": (self.status == "completed"
                                             and self.selected_media_confirmed
                                             == self.selected_media_total),
                "whole_card_covered": self.whole_card_covered,
            },
            "removal": {"status": "not_requested", "ready": None},
            "last_verified_at": self.last_verified_at,
            "issues": list(self.issues),
            "progress_events": list(self.progress_events),
            "backend_errors": list(self.backend_errors),
        }


def create_job(
    store: StateStore,
    backend: TargetBackend,
    plan: ImportPlan,
    job_id: str | None = None,
) -> str:
    """Save an immutable import plan and its selected members before transfer."""
    configuration = plan.effective_configuration
    target = configuration.get("target", {})
    if target.get("kind") not in ("local", "ssh", "nfs") or not target.get("root"):
        raise JobError("real imports require a configured target root")
    if not backend.root_matches(os.fsencode(target["root"])):
        raise JobError("backend root does not match the target root in the saved plan")
    diagnosis = diagnose_backend(backend)
    if not diagnosis.initialized or not diagnosis.target_uuid:
        raise JobError("target is not initialized; run init-target before importing")
    if not all((diagnosis.hardlinks, diagnosis.file_fsync, diagnosis.directory_fsync)):
        raise JobError("target identity does not record all required durability capabilities")
    if job_id is None:
        job_id = str(uuid.uuid4())
    try:
        if str(uuid.UUID(job_id)) != job_id:
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise JobError("job identifier must be a canonical UUID") from exc

    grouped: dict[str, list[Mapping]] = {}
    mapping_by_source = {mapping.source_rel: mapping for mapping in plan.mappings}
    for mapping in plan.mappings:
        grouped.setdefault(_group_id(mapping), []).append(mapping)
    for group in plan.groups:
        grouped.setdefault(group.key, [])

    created_at = _now()
    saved_plan = plan.to_json_bytes().decode("utf-8")
    source_descriptor = json.dumps(plan.source.to_json(), ensure_ascii=False, separators=(",", ":"))
    effective_config = json.dumps(configuration, ensure_ascii=False, separators=(",", ":"))
    entries_by_path = {entry.rel_path: entry for entry in plan.entries}
    issue_by_path: dict[bytes, list[str]] = {}
    for issue in plan.issues:
        if issue.path is not None:
            issue_by_path.setdefault(issue.path, []).append(issue.code)

    with store.transaction() as connection:
        target_row = connection.execute(
            "SELECT root, filesystem_type FROM targets WHERE target_uuid=?",
            (diagnosis.target_uuid,),
        ).fetchone()
        if target_row is None:
            connection.execute(
                "INSERT INTO targets VALUES (?, ?, ?, ?)",
                (
                    diagnosis.target_uuid,
                    backend.root,
                    diagnosis.filesystem_type,
                    created_at,
                ),
            )
        elif not backend.root_matches(bytes(target_row[0])):
            raise JobError("target UUID is already registered for a different root")
        connection.execute(
            """
            INSERT INTO jobs(job_id, target_uuid, source_descriptor, saved_plan,
                             effective_config, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'planned', ?, ?)
            """,
            (
                job_id,
                diagnosis.target_uuid,
                source_descriptor,
                saved_plan,
                effective_config,
                created_at,
                created_at,
            ),
        )
        for group_key in sorted(grouped):
            connection.execute(
                "INSERT INTO groups(job_id, group_id, state) VALUES (?, ?, 'pending')",
                (job_id, group_key),
            )
        for entry in plan.entries:
            mapping = mapping_by_source.get(entry.rel_path)
            group_key = _group_id(mapping) if mapping is not None else None
            if mapping is None:
                state = entry.classification
            elif mapping.dest_rel is None or mapping.status == "error":
                state = "failed"
            else:
                state = "pending"
            connection.execute(
                """
                INSERT INTO inventory_entries(job_id, source_path, destination_path,
                                              group_id, state, source_sha256, size, issue)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    entry.rel_path,
                    mapping.dest_rel if mapping else None,
                    group_key,
                    state,
                    entry.sha256,
                    entry.size,
                    ",".join(issue_by_path.get(entry.rel_path, [])) or None,
                ),
            )
        for mapping in plan.mappings:
            if mapping.source_rel not in entries_by_path:
                raise JobError("plan mapping has no matching inventory entry")
    return job_id


def _challenge_target_route(backend: TargetBackend, target_uuid: str) -> None:
    """Run a backend's per-run route challenge, when it provides one.

    The NFS backend proves both access routes still address the recorded
    target before media transfer; local and SSH backends need no extra probe.
    """
    challenge = getattr(backend, "challenge_routes", None)
    if challenge is None:
        return
    observed = challenge()
    if observed != target_uuid:
        raise JobError(
            "target route challenge reported a different target identity; "
            "refusing to transfer"
        )


def _load_job(
    store: StateStore, backend: TargetBackend, job_id: str
) -> tuple[ImportPlan, str, bytes]:
    connection = store.connect()
    try:
        row = connection.execute(
            """
            SELECT j.target_uuid, j.saved_plan, t.root
            FROM jobs AS j JOIN targets AS t ON t.target_uuid=j.target_uuid
            WHERE j.job_id=?
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise JobError(f"job {job_id!r} was not found")
        target_uuid, saved_plan, registered_root = row
        plan = ImportPlan.from_json(json.loads(saved_plan))
    finally:
        connection.close()

    if not backend.root_matches(bytes(registered_root)):
        raise JobError("resume target root does not match the journal target")
    diagnosis = diagnose_backend(backend)
    if not diagnosis.initialized or diagnosis.target_uuid != target_uuid:
        raise JobError("resume target identity does not match the journal")
    source_root = os.path.realpath(plan.source.root)
    if source_root != plan.source.root or not os.path.isdir(source_root):
        raise JobError("saved source root is unavailable or no longer canonical")
    current_descriptor = build_source_descriptor(source_root)
    if current_descriptor.source_key != plan.source.source_key:
        raise JobError("source identity differs from the saved import plan")
    return plan, target_uuid, bytes(registered_root)


def job_source_root(store: StateStore, job_id: str) -> bytes:
    """Read the saved source root without opening source media."""
    connection = store.connect()
    try:
        row = connection.execute(
            "SELECT saved_plan FROM jobs WHERE job_id=?",
            (job_id,),
        ).fetchone()
        if row is None:
            raise JobError(f"job {job_id!r} was not found")
        return ImportPlan.from_json(json.loads(row[0])).source.root
    finally:
        connection.close()


def job_target_root(store: StateStore, job_id: str) -> bytes:
    """Read the registered target root for a saved job."""
    connection = store.connect()
    try:
        row = connection.execute(
            """
            SELECT t.root FROM jobs AS j
            JOIN targets AS t ON t.target_uuid=j.target_uuid
            WHERE j.job_id=?
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise JobError(f"job {job_id!r} was not found")
        return bytes(row[0])
    finally:
        connection.close()


def job_saved_configuration(store: StateStore, job_id: str) -> dict:
    """Read the effective configuration recorded with a saved job."""
    connection = store.connect()
    try:
        row = connection.execute(
            "SELECT effective_config FROM jobs WHERE job_id=?",
            (job_id,),
        ).fetchone()
        if row is None:
            raise JobError(f"job {job_id!r} was not found")
        configuration = json.loads(row[0])
    finally:
        connection.close()
    if not isinstance(configuration, dict):
        raise JobError("saved job configuration is not a JSON object")
    return configuration


def _record_file_state(
    store: StateStore,
    job_id: str,
    mapping: Mapping,
    group_key: str,
    state: str,
    *,
    attempt_id: str | None = None,
    digest: str | None = None,
    size: int | None = None,
    verified_at: str | None = None,
    issue: str | None = None,
) -> None:
    with store.transaction() as connection:
        connection.execute(
            """
            UPDATE inventory_entries
            SET state=?, source_sha256=COALESCE(?, source_sha256),
                size=COALESCE(?, size), verified_at=?, issue=?
            WHERE job_id=? AND source_path=?
            """,
            (state, digest, size, verified_at, issue, job_id, mapping.source_rel),
        )
        if attempt_id is not None:
            connection.execute(
                """
                UPDATE transfers SET state=?, sha256=?, size=?, updated_at=?
                WHERE job_id=? AND source_path=? AND attempt_id=?
                """,
                (state, digest, size, _now(), job_id, mapping.source_rel, attempt_id),
            )
        if state == "failed":
            connection.execute(
                "UPDATE groups SET state='incomplete' WHERE job_id=? AND group_id=?",
                (job_id, group_key),
            )


def _current_inventory(
    source_root: bytes, exclude_globs: list[str]
) -> tuple[set[bytes], set[bytes], bool, bool]:
    inventory = scan_tree(source_root, exclude_globs)
    all_paths = {entry.rel_path for entry in inventory.entries if entry.classification == "file"}
    files = {
        entry.rel_path: None for entry in inventory.entries if entry.classification == "file"
    }
    classifications = classify_files(files)
    selected = {
        path
        for path, classification in classifications.items()
        if classification.classification in ("media", "sidecar")
    }
    unresolved = not inventory.complete or any(
        entry.classification
        in ("unknown", "unsupported", "excluded", "unreadable", "symlink", "mount")
        for entry in inventory.entries
    ) or any(
        classification.classification not in ("media", "sidecar")
        for classification in classifications.values()
    )
    return selected, all_paths, inventory.complete, unresolved


def _saved_effective_config(plan: ImportPlan) -> EffectiveConfig:
    saved = plan.effective_configuration
    target = Target(**saved["target"])
    time_config = saved["time"]
    return EffectiveConfig(
        target=target,
        template=saved["naming"]["template"],
        photo_priority=list(time_config["photo_priority"]),
        video_priority=list(time_config["video_priority"]),
        quicktime_utc=time_config["quicktime_utc"],
        timezone_policy=time_config["timezone_policy"],
        source_timezone=time_config["source_timezone"],
        time_overrides=list(time_config["overrides"]),
        exclude_globs=list(saved["rules"]["exclude_globs"]),
        batch_files=saved["transfer"]["batch_files"],
        timeout_seconds=saved["transfer"]["timeout_seconds"],
        device_automation=saved["device"]["automation"],
        profile=saved["profile"],
    )


def _reallocate_conflicted_group(
    store: StateStore,
    plan: ImportPlan,
    job_id: str,
    group_key: str,
) -> None:
    """Re-plan a late target collision and persist the group's new destinations."""
    replanned = plan_import(plan.source.root, _saved_effective_config(plan))
    saved_entries = {entry.rel_path: entry for entry in plan.entries}
    fresh_entries = {entry.rel_path: entry for entry in replanned.entries}
    current_by_source = {mapping.source_rel: mapping for mapping in plan.mappings}
    fresh_by_source = {mapping.source_rel: mapping for mapping in replanned.mappings}
    group_sources = [
        mapping.source_rel
        for mapping in plan.mappings
        if _group_id(mapping) == group_key
    ]
    fresh_group_sources = {
        mapping.source_rel
        for mapping in replanned.mappings
        if _group_id(mapping) == group_key
    }
    # Only the affected group has to remain stable. Independent groups may
    # have failed or vanished from the source without their problems
    # blocking this group's collision resolution.
    if set(group_sources) != fresh_group_sources:
        raise VerificationError(
            "source selection of the affected group changed while resolving "
            "a destination collision"
        )
    for source_rel in group_sources:
        saved_entry = saved_entries.get(source_rel)
        fresh_entry = fresh_entries.get(source_rel)
        if (
            saved_entry is None
            or fresh_entry is None
            or saved_entry.sha256 != fresh_entry.sha256
            or saved_entry.size != fresh_entry.size
        ):
            raise VerificationError(
                "source content of the affected group changed while resolving "
                "a destination collision"
            )

    # The job's remaining groups keep the destinations reserved by the
    # saved plan. They are not necessarily published at the target yet, so
    # the fresh plan cannot see them; they must stay off limits here.
    reserved_destinations = {
        mapping.dest_rel
        for mapping in plan.mappings
        if mapping.dest_rel is not None and _group_id(mapping) != group_key
    }

    changes: list[tuple[Mapping, Mapping]] = []
    for source_rel in group_sources:
        current = current_by_source[source_rel]
        replacement = fresh_by_source[source_rel]
        if replacement.dest_rel is None or replacement.status == "error":
            raise VerificationError(
                f"planner could not allocate a safe collision destination for "
                f"{source_rel!r}"
            )
        if replacement.dest_rel in reserved_destinations:
            raise VerificationError(
                f"planner proposed a destination reserved by another group of "
                f"this job for {source_rel!r}"
            )
        if replacement.dest_rel == current.dest_rel:
            raise VerificationError(
                f"planner did not resolve the occupied destination for {source_rel!r}"
            )
        changes.append((current, replacement))

    for current, replacement in changes:
        current.dest_rel = replacement.dest_rel
        current.status = replacement.status
        current.warnings = list(replacement.warnings)

    saved_plan = plan.to_json_bytes().decode("utf-8")
    with store.transaction() as connection:
        for current, _replacement in changes:
            connection.execute(
                """
                UPDATE inventory_entries SET destination_path=?
                WHERE job_id=? AND source_path=?
                """,
                (current.dest_rel, job_id, current.source_rel),
            )
        connection.execute(
            "UPDATE jobs SET saved_plan=?, updated_at=? WHERE job_id=?",
            (saved_plan, _now(), job_id),
        )


def resume_job(
    store: StateStore,
    backend: TargetBackend,
    job_id: str,
    *,
    source_claim: SourceClaim | None = None,
    progress: Callable[[dict], None] | None = None,
    cancellation_check: Callable[[], None] | None = None,
) -> JobResult:
    """Claim source ownership for CLI and direct core/service clients alike."""
    connection = store.connect()
    try:
        row = connection.execute("SELECT saved_plan FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    finally:
        connection.close()
    observation = (json.loads(row[0])["source"].get("removable_observation") if row else None)
    with source_claim_scope(
        job_source_root(store, job_id),
        device_number=observation["device_number"] if observation else None,
        existing_claim=source_claim,
    ) as claim:
        try:
            return _resume_observed_job(store, backend, job_id, row, observation, progress, cancellation_check)
        except NfsWorkerPendingError:
            claim.detach()
            raise


def _resume_observed_job(store, backend, job_id, row, observation, progress=None, cancellation_check=None) -> JobResult:
    """Apply persistent device observations to all source access and confirmation."""
    if observation is None:
        return _resume_job(store, backend, job_id, progress, cancellation_check)
    from mdma.removable import UDisks

    try:
        with guarded_source(UDisks().guard(observation)):
            try:
                result = _resume_job(store, backend, job_id, progress, cancellation_check)
            except (OSError, ValueError):
                # Inventory/path operations can fail before a guarded file
                # read when the mount vanishes. Re-resolve the medium so the
                # normal interruption handler also finalizes these jobs.
                # Preserve the original error if the source is still stable.
                check_source_guard()
                raise
            check_source_guard()
            return result
    except SourceChangedError as exc:
        with store.transaction() as connection:
            connection.execute("UPDATE jobs SET status='interrupted', updated_at=? WHERE job_id=?",
                               (_now(), job_id))
            connection.execute("UPDATE groups SET state='incomplete', confirmed_at=NULL "
                               "WHERE job_id=?", (job_id,))
            connection.execute("UPDATE inventory_entries SET state='failed', verified_at=NULL, "
                               "issue=? WHERE job_id=? AND group_id IS NOT NULL",
                               ("The source changed during import.", job_id))
        plan = ImportPlan.from_json(json.loads(row[0]))
        return JobResult(job_id, "interrupted", 0, len(plan.mappings), 0,
                         len({_group_id(mapping) for mapping in plan.mappings}), False,
                         None, ["The source changed during import."],
                         backend_errors=[classify_backend_error(exc, operation="source")])


def _resume_job(store: StateStore, backend: TargetBackend, job_id: str,
                progress: Callable[[dict], None] | None = None,
                cancellation_check: Callable[[], None] | None = None) -> JobResult:
    """Resume from the saved plan after freshly reconciling source and target bytes."""
    check_cancel = cancellation_check or (lambda: None)
    check_cancel()
    plan, target_uuid, _target_root = _load_job(store, backend, job_id)
    _challenge_target_route(backend, target_uuid)
    source_root = plan.source.root
    saved_selected = {mapping.source_rel for mapping in plan.mappings}
    exclude_globs = plan.effective_configuration.get("rules", {}).get("exclude_globs", [])
    current_selected, current_paths, inventory_complete, unresolved_inventory = _current_inventory(
        source_root, exclude_globs
    )
    new_selected = current_selected - saved_selected
    missing_selected = saved_selected - current_paths
    inventory_changed = bool(
        new_selected or missing_selected or not inventory_complete or not plan.complete
    )
    issues: list[str] = []
    backend_errors: list[dict] = []
    backend_kind = plan.effective_configuration.get("target", {}).get("kind", "unknown")

    def record_error(exc, operation):
        error = classify_backend_error(exc, backend_kind, operation)
        backend_errors.append(error)
        return error["message"]

    def cleanup_staging(group_key):
        nonlocal cleanup_failed
        try:
            cleanup_issues = backend.cleanup_job_staging(job_id)
        except NfsWorkerPendingError:
            raise
        except Exception as exc:
            cleanup_failed = True
            issues.append(f"group {group_key}: {record_error(exc, 'cleanup')}")
            return
        for _ in cleanup_issues:
            cleanup_failed = True
            message = record_error(TargetError('staging cleanup requires attention'), 'cleanup')
            issues.append(f"group {group_key}: {message}")

    if new_selected:
        issues.append(
            "selected source inventory changed; new selected files require a new plan"
        )
    if missing_selected:
        issues.append("one or more planned source files are missing from the current inventory")
    if not inventory_complete:
        issues.append("current source inventory is incomplete")
    if not plan.complete:
        issues.append("saved plan was created from an incomplete source inventory")
    if unresolved_inventory:
        issues.append(
            "source inventory contains unknown, unsupported, excluded, unreadable, "
            "symlink, or mount entries; whole-card coverage is not claimable"
        )

    now = _now()
    with store.transaction() as connection:
        connection.execute(
            "UPDATE jobs SET status='running', updated_at=? WHERE job_id=?",
            (now, job_id),
        )
        connection.execute(
            """
            UPDATE groups SET state='pending', receipt_path=NULL, confirmed_at=NULL
            WHERE job_id=?
            """,
            (job_id,),
        )
        connection.execute(
            """
            UPDATE inventory_entries SET state='pending', verified_at=NULL
            WHERE job_id=? AND state='confirmed'
            """,
            (job_id,),
        )

    mappings_by_group: dict[str, list[Mapping]] = {}
    for mapping in plan.mappings:
        mappings_by_group.setdefault(_group_id(mapping), []).append(mapping)
    entry_hints = {
        entry.rel_path: (entry.sha256, entry.size) for entry in plan.entries
    }
    adopted_paths: set[bytes] = set()
    reserved_destinations = {
        mapping.dest_rel for mapping in plan.mappings if mapping.dest_rel is not None
    }
    last_verified_at: str | None = None
    cleanup_failed = False
    progress_events: list[dict] = []
    sequence = 0
    transferred_bytes = 0
    verified_bytes = 0
    files_completed = 0
    total_size_values = [
        entries.size for entries in plan.entries if entries.rel_path in saved_selected
    ]
    total_bytes = (
        sum(value for value in total_size_values if value is not None)
        if all(value is not None for value in total_size_values)
        else None
    )

    def emit_progress(
        phase: str,
        outcome: str | None = None,
        event_issues: list[str] | None = None,
    ) -> None:
        nonlocal sequence
        event = {
            "schema": "mdma.progress-event",
            "version": 1,
            "job_id": job_id,
            "sequence": sequence,
            "phase": phase,
            "files_completed": files_completed,
            "files_total": len(plan.mappings),
            "transferred_bytes": transferred_bytes,
            "verified_bytes": verified_bytes,
            "total_bytes": total_bytes,
            "issues": list(event_issues or []),
            "backend_errors": list(backend_errors),
            "outcome": outcome,
        }
        if phase == 'target_verification':
            # Backends do not report incremental hash progress. These are
            # phase-local counters; aggregate verified bytes remain distinct.
            event['phase_bytes_completed'] = None
            event['phase_bytes_total'] = None
        progress_events.append(event)
        if progress is not None:
            # Consumers must not be able to mutate the historical result.
            progress({**event, "issues": list(event["issues"])})
        sequence += 1

    emit_progress("reconciling")

    for group_key, mappings in sorted(mappings_by_group.items()):
        check_cancel()
        collision_error: str | None = None
        # Members already verified in the current group attempt. A collision
        # discovered mid-transfer reallocates the whole group, so verified
        # members restart with it on the fresh destinations.
        attempt_verified: dict[bytes, tuple[int, bool]] = {}
        # Members that failed in this run stay failed across collision
        # restarts: integrity failures are never retried automatically, so a
        # restart must not turn a failed member into a confirmed copy.
        failed_members: set[bytes] = set()
        restart_group = True
        while restart_group:
            restart_group = False
            verified_candidates = {}
            attempt_verified.clear()
            while True:
                collision_source: bytes | None = None
                for mapping in sorted(mappings, key=lambda value: value.source_rel):
                    check_cancel()
                    if mapping.dest_rel is None or mapping.status == "error":
                        continue
                    if mapping.source_rel in failed_members:
                        # Failed members are never transferred again in this
                        # run, so their destination occupancy cannot collide.
                        continue
                    try:
                        target_entry = backend.stat_entry(mapping.dest_rel)
                        if target_entry is None or not stat.S_ISREG(
                            target_entry.st_mode
                        ):
                            continue
                        verified_candidates[mapping.source_rel] = verify_existing_candidate(
                            backend,
                            os.path.join(source_root, mapping.source_rel),
                            mapping.dest_rel,
                            **({'phase_callback': emit_progress} if progress else {}),
                        )
                    except DestinationConflictError:
                        collision_source = mapping.source_rel
                        break
                    except NfsWorkerPendingError:
                        # A supervised NFS worker may still hold the medium and
                        # the source claim; never treat this as a per-file
                        # failure that lets the run continue.
                        raise
                    except (OSError, TargetError) as exc:
                        # Only classified transient errors may be attempted
                        # again in the per-file pass. All other failures stand
                        # for this run, including integrity and persistence errors.
                        if _is_retryable(exc):
                            continue
                        message = record_error(exc, "candidate")
                        issues.append(f"{mapping.source_rel!r}: {message}")
                        _record_file_state(
                            store, job_id, mapping, group_key, "failed", issue=message
                        )
                        failed_members.add(mapping.source_rel)
                        emit_progress("file-failed", "incomplete", [message])
                        continue
                if collision_source is None:
                    break
                try:
                    _reallocate_conflicted_group(store, plan, job_id, group_key)
                except NfsWorkerPendingError:
                    raise
                except (OSError, TargetError, ValueError) as exc:
                    collision_error = record_error(exc, "collision")
                    break
                verified_candidates.clear()
                emit_progress(
                    "destination-resolved",
                    event_issues=[
                        f"occupied destination for {collision_source!r} was suffixed"
                    ],
                )

            if collision_error is not None:
                break

            for mapping in sorted(mappings, key=lambda value: value.source_rel):
                check_cancel()
                if mapping.dest_rel is None or mapping.status == "error":
                    message = "saved plan has no valid destination"
                    issues.append(f"{mapping.source_rel!r}: {message}")
                    _record_file_state(
                        store, job_id, mapping, group_key, "failed", issue=message
                    )
                    continue
                if mapping.source_rel in failed_members:
                    # The recorded failure stands; a collision restart never
                    # retries a failed member automatically.
                    continue
                emit_progress("file-started")
                source_path = os.path.join(source_root, mapping.source_rel)
                attempt_id: str | None = None
                verified = None
                copied = False
                last_error: Exception | None = None
                for retry_number in range(len(_RETRY_DELAYS) + 1):
                    check_cancel()
                    attempt_id = str(uuid.uuid4())
                    transfer_id = str(uuid.uuid4())
                    with store.transaction() as connection:
                        connection.execute(
                            """
                            INSERT INTO transfers(transfer_id, job_id, source_path,
                                                  destination_path, attempt_id, state, updated_at)
                            VALUES (?, ?, ?, ?, ?, 'transferring', ?)
                            """,
                            (
                                transfer_id,
                                job_id,
                                mapping.source_rel,
                                mapping.dest_rel,
                                attempt_id,
                                _now(),
                            ),
                        )
                        connection.execute(
                            """
                            UPDATE inventory_entries SET state='transferring', issue=NULL
                            WHERE job_id=? AND source_path=?
                            """,
                            (job_id, mapping.source_rel),
                        )
                    try:
                        target_entry = backend.stat_entry(mapping.dest_rel)
                        if target_entry is not None:
                            if stat.S_ISLNK(target_entry.st_mode) or not stat.S_ISREG(
                                target_entry.st_mode
                            ):
                                raise VerificationError(
                                    "existing destination is not a regular file"
                                )
                            copied = False
                            verified = verified_candidates.pop(mapping.source_rel, None)
                            if verified is None:
                                verified = verify_existing_candidate(
                                    backend, source_path, mapping.dest_rel,
                                    **({'phase_callback': emit_progress} if progress else {}),
                                )
                        else:
                            copied = False
                            verified = None
                            # Index candidates may hold this content under an
                            # existing archive name. Adoption happens only
                            # after a complete fresh source/target hash pair;
                            # a stale same-size/mtime candidate is rejected
                            # here and the importer falls back to copying.
                            reserved = reserved_destinations - {mapping.dest_rel}
                            for candidate in _index_adoption_candidates(
                                store,
                                target_uuid,
                                *entry_hints.get(mapping.source_rel, (None, None)),
                                reserved,
                                adopted_paths,
                            ):
                                try:
                                    verified = verify_existing_candidate(
                                        backend, source_path, candidate,
                                        **({'phase_callback': emit_progress} if progress else {}),
                                    )
                                except DestinationConflictError:
                                    continue
                                except NfsWorkerPendingError:
                                    raise
                                except (OSError, TargetError):
                                    raise
                                break
                            if verified is not None:
                                _adopt_index_candidate(
                                    store,
                                    plan,
                                    job_id,
                                    mapping,
                                    candidate,
                                )
                                adopted_paths.add(candidate)
                                reserved_destinations.discard(mapping.dest_rel)
                                reserved_destinations.add(candidate)
                                emit_progress(
                                    "file-adopted",
                                    event_issues=[
                                        f"content adopted from existing archive file "
                                        f"{candidate!r}"
                                    ],
                                )
                            else:
                                copied = True
                                try:
                                    verified = copy_verified_file(
                                        backend,
                                        source_path,
                                        mapping.dest_rel,
                                        job_id,
                                        attempt_id,
                                        **({'phase_callback': emit_progress} if progress else {}),
                                    )
                                except FileExistsError:
                                    copied = False
                                    verified = verify_existing_candidate(
                                        backend, source_path, mapping.dest_rel,
                                        **({'phase_callback': emit_progress} if progress else {}),
                                    )
                        last_error = None
                        break
                    except DestinationConflictError:
                        # A competing process occupied the planned destination
                        # with different bytes after the group pre-pass, for
                        # example just before the no-replace link. Resolve it
                        # group-wise and restart the group on the reallocated
                        # destinations instead of leaving the group incomplete.
                        try:
                            _reallocate_conflicted_group(store, plan, job_id, group_key)
                        except NfsWorkerPendingError:
                            raise
                        except (OSError, TargetError, ValueError) as exc:
                            collision_error = record_error(exc, "collision")
                        else:
                            restart_group = True
                            emit_progress(
                                "destination-resolved",
                                event_issues=[
                                    f"occupied destination for {mapping.source_rel!r} "
                                    f"was suffixed"
                                ],
                            )
                        break
                    except NfsWorkerPendingError:
                        # Propagate immediately: the worker still has access
                        # and the operation must remain unconfirmed.
                        raise
                    except Exception as exc:
                        last_error = exc
                        if not _is_retryable(exc) or retry_number == len(_RETRY_DELAYS):
                            break
                        with store.transaction() as connection:
                            connection.execute(
                                """
                                UPDATE transfers SET state='retrying', updated_at=?
                                WHERE job_id=? AND source_path=? AND attempt_id=?
                                """,
                                (_now(), job_id, mapping.source_rel, attempt_id),
                            )
                        delay = _RETRY_DELAYS[retry_number]
                        emit_progress(
                            "retrying",
                            "retrying",
                            [f"attempt failed transiently; retry in {delay}s"],
                        )
                        time.sleep(delay)

                if restart_group or collision_error is not None:
                    break

                check_cancel()

                if verified is not None and attempt_id is not None:
                    last_verified_at = verified.verified_at
                    files_completed += 1
                    verified_bytes += verified.size
                    if copied:
                        transferred_bytes += verified.size
                    _record_file_state(
                        store,
                        job_id,
                        mapping,
                        group_key,
                        "verified",
                        attempt_id=attempt_id,
                        digest=verified.sha256,
                        size=verified.size,
                        verified_at=verified.verified_at,
                    )
                    attempt_verified[mapping.source_rel] = (verified.size, copied)
                    emit_progress("file-verified")
                    # Test-only synchronization point: a destination file of
                    # this run is published and verified, no target receipt of
                    # this group exists yet.
                    barriers.reach(barriers.PUBLICATION)
                else:
                    message = (record_error(last_error, "transfer") if last_error is not None
                               else "transfer did not produce verified content")
                    issues.append(f"{mapping.source_rel!r}: {message}")
                    _record_file_state(
                        store,
                        job_id,
                        mapping,
                        group_key,
                        "failed",
                        attempt_id=attempt_id,
                        issue=message,
                    )
                    failed_members.add(mapping.source_rel)
                    emit_progress("file-failed", "incomplete", [message])

            if restart_group and collision_error is None:
                # The group restarts on its reallocated destinations; members
                # verified before the collision are transferred again under
                # their new names, so discount their progress counters.
                for size, was_copied in attempt_verified.values():
                    files_completed -= 1
                    verified_bytes -= size
                    if was_copied:
                        transferred_bytes -= size
                continue

        if collision_error is not None:
            message = f"destination collision could not be safely resolved: {collision_error}"
            for mapping in mappings:
                issues.append(f"{mapping.source_rel!r}: {message}")
                _record_file_state(
                    store, job_id, mapping, group_key, "failed", issue=message
                )
            emit_progress("group-incomplete", "incomplete", [message])
            cleanup_staging(group_key)
            continue

        connection = store.connect()
        try:
            failed = connection.execute(
                """
                SELECT count(*) FROM inventory_entries
                WHERE job_id=? AND group_id=? AND state!='verified'
                """,
                (job_id, group_key),
            ).fetchone()[0]
        finally:
            connection.close()
        if not failed:
            check_cancel()
            try:
                check_source_guard()
                if progress:
                    emit_progress('finalizing')
                confirm_group(store, backend, job_id, group_key, str(uuid.uuid4()))
                emit_progress("group-confirmed")
                # Test-only synchronization point: the local journal commit of
                # this group is durable and the job is not finalized yet.
                barriers.reach(barriers.LOCAL_COMMIT)
            except NfsWorkerPendingError:
                raise
            except Exception as exc:
                message = record_error(exc, "receipt")
                issues.append(f"group {group_key}: {message}")
                emit_progress("group-incomplete", "incomplete", [message])
                with store.transaction() as connection:
                    connection.execute(
                        "UPDATE groups SET state='incomplete' WHERE job_id=? AND group_id=?",
                        (job_id, group_key),
                    )
        cleanup_staging(group_key)

    check_cancel()
    final_selected, _final_paths, final_inventory_complete, final_unresolved = _current_inventory(
        source_root, exclude_globs
    )
    if final_selected != current_selected or not final_inventory_complete:
        inventory_changed = True
        issues.append("source inventory changed while the import was running")
    if final_unresolved and not unresolved_inventory:
        issues.append(
            "final source inventory contains unknown, unsupported, excluded, unreadable, "
            "symlink, or mount entries; whole-card coverage is not claimable"
        )

    connection = store.connect()
    try:
        confirmed_rows = connection.execute(
            """
            SELECT source_path, destination_path, group_id, source_sha256, size
            FROM inventory_entries
            WHERE job_id=? AND state='confirmed'
            ORDER BY group_id, source_path
            """,
            (job_id,),
        ).fetchall()
    finally:
        connection.close()

    invalid_groups: set[str] = set()
    for source_rel, destination_rel, group_key, expected_digest, expected_size in confirmed_rows:
        try:
            emit_progress('source_hashing')
            source_snapshot = hash_source(os.path.join(source_root, bytes(source_rel)))
            emit_progress('target_verification')
            target_hash, target_size, _before, _after = backend.hash(bytes(destination_rel))
            if (
                source_snapshot.sha256 != expected_digest
                or source_snapshot.size != expected_size
                or target_hash != expected_digest
                or target_size != expected_size
            ):
                raise VerificationError("source or destination changed before job completion")
        except NfsWorkerPendingError:
            raise
        except Exception as exc:
            invalid_groups.add(group_key)
            message = record_error(exc, "final_verification")
            issues.append(f"{bytes(source_rel)!r}: final verification failed: {message}")

    if invalid_groups:
        with store.transaction() as connection:
            for group_key in invalid_groups:
                connection.execute(
                    "UPDATE groups SET state='incomplete' WHERE job_id=? AND group_id=?",
                    (job_id, group_key),
                )
                connection.execute(
                    """
                    UPDATE inventory_entries SET state='failed',
                        issue='source or destination changed before job completion'
                    WHERE job_id=? AND group_id=?
                    """,
                    (job_id, group_key),
                )

    connection = store.connect()
    try:
        selected_total = len(plan.mappings)
        confirmed_files = connection.execute(
            """
            SELECT count(*) FROM inventory_entries
            WHERE job_id=? AND group_id IS NOT NULL AND state='confirmed'
            """,
            (job_id,),
        ).fetchone()[0]
        confirmed_groups, total_groups = connection.execute(
            """
            SELECT
                sum(CASE WHEN state='confirmed' THEN 1 ELSE 0 END),
                count(*)
            FROM groups WHERE job_id=?
            """,
            (job_id,),
        ).fetchone()
        confirmed_groups = confirmed_groups or 0
        total_groups = total_groups or 0
    finally:
        connection.close()

    fully_confirmed = confirmed_files == selected_total and confirmed_groups == total_groups
    status = (
        "completed"
        if fully_confirmed and not inventory_changed and not cleanup_failed
        else "incomplete"
    )
    emit_progress("completed" if status == "completed" else "incomplete", status, issues)
    whole_card = status == "completed" and not unresolved_inventory and not final_unresolved
    finished_at = _now()
    with store.transaction() as connection:
        connection.execute(
            "UPDATE jobs SET status=?, updated_at=?, last_verified_at=? WHERE job_id=?",
            (status, finished_at, last_verified_at, job_id),
        )
    return JobResult(
        job_id=job_id,
        status=status,
        selected_media_confirmed=confirmed_files,
        selected_media_total=selected_total,
        confirmed_groups=confirmed_groups,
        total_groups=total_groups,
        whole_card_covered=whole_card,
        last_verified_at=last_verified_at,
        issues=issues,
        progress_events=progress_events,
        backend_errors=backend_errors,
    )


def job_status(store: StateStore, job_id: str) -> dict:
    """Return historical journal status without re-reading target media."""
    connection = store.connect()
    try:
        row = connection.execute(
            """
            SELECT status, created_at, updated_at, last_verified_at
            FROM jobs WHERE job_id=?
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise JobError(f"job {job_id!r} was not found")
        group_rows = connection.execute(
            "SELECT state, count(*) FROM groups WHERE job_id=? GROUP BY state",
            (job_id,),
        ).fetchall()
        entry_rows = connection.execute(
            "SELECT state, count(*) FROM inventory_entries WHERE job_id=? GROUP BY state",
            (job_id,),
        ).fetchall()
    finally:
        connection.close()
    return {
        "schema": "mdma.job-status",
        "version": 1,
        "job_id": job_id,
        "status": row[0],
        "created_at": row[1],
        "updated_at": row[2],
        "last_verified_at": row[3],
        "historical": True,
        "groups": {state: count for state, count in group_rows},
        "entries": {state: count for state, count in entry_rows},
    }
