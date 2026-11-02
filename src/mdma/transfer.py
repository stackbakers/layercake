"""Verified local file transfer and no-replace publication."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Callable

from mdma.sourceio import SourceSnapshot, hash_source
from mdma.targets import TargetBackend, TargetError


class VerificationError(TargetError):
    """A source, staged file or published destination failed verification."""


class DestinationConflictError(VerificationError):
    """An occupied destination contains different bytes from the source."""


@dataclass(frozen=True)
class VerifiedCopy:
    source_path: bytes
    destination_path: bytes
    sha256: str
    size: int
    source_snapshot: SourceSnapshot
    verified_at: str


def copy_verified_file(
    backend: TargetBackend,
    source_path: str | bytes,
    destination_path: bytes,
    job_id: str,
    attempt_id: str,
    destination_mode: int = 0o644,
    buffer_size: int = 8 * 1024 * 1024,
    phase_callback: Callable[[str], None] | None = None,
) -> VerifiedCopy:
    """Hash, copy, durably publish without replacement, and reread the final path."""
    if not 0 <= destination_mode <= 0o7777:
        raise ValueError("destination_mode must be a valid permission mode")
    source_path = os.fsencode(source_path)
    if phase_callback:
        phase_callback('source_hashing')
    snapshot = hash_source(source_path, buffer_size)
    staging_path = backend.create_staging(job_id, attempt_id)
    try:
        if phase_callback:
            phase_callback('copying')
        stream_hash, copied_size = backend.stage_from_source(
            staging_path, source_path, snapshot, destination_mode
        )
        if stream_hash != snapshot.sha256 or copied_size != snapshot.size:
            raise VerificationError("copy stream differs from the complete source hash")

        if phase_callback:
            phase_callback('target_verification')
        backend.flush(staging_path)
        staging_rel = os.path.relpath(staging_path, backend.root)
        staged_hash, staged_size, _before, _after = backend.hash(staging_rel)
        if staged_hash != snapshot.sha256 or staged_size != snapshot.size:
            raise VerificationError("staged destination differs from the source hash")

        backend.publish_no_replace(staging_path, destination_path)
        final_hash, final_size, _before, _after = backend.hash(destination_path)
        if final_hash != snapshot.sha256 or final_size != snapshot.size:
            raise VerificationError("published destination differs from the source hash")

        return VerifiedCopy(
            source_path=source_path,
            destination_path=destination_path,
            sha256=final_hash,
            size=final_size,
            source_snapshot=snapshot,
            verified_at=datetime.now(UTC).isoformat(),
        )
    finally:
        backend.release_staging(staging_path)


def verify_existing_candidate(
    backend: TargetBackend,
    source_path: str | bytes,
    destination_path: bytes,
    buffer_size: int = 8 * 1024 * 1024,
    phase_callback: Callable[[str], None] | None = None,
) -> VerifiedCopy:
    """Freshly hash and synchronize an existing target before treating it as a duplicate."""
    source_path = os.fsencode(source_path)
    if phase_callback:
        phase_callback('source_hashing')
    snapshot = hash_source(source_path, buffer_size)
    if phase_callback:
        phase_callback('target_verification')
    backend.sync_existing(destination_path)
    target_hash, target_size, _before, _after = backend.hash(destination_path)
    if target_hash != snapshot.sha256 or target_size != snapshot.size:
        raise DestinationConflictError(
            "existing destination does not match the current source"
        )

    # A second source stat check closes the window in which the target was
    # being synchronized and hashed.
    if phase_callback:
        phase_callback('source_hashing')
    current = hash_source(source_path, buffer_size)
    if current != snapshot:
        raise VerificationError("source changed while verifying an existing destination")
    return VerifiedCopy(
        source_path=source_path,
        destination_path=destination_path,
        sha256=target_hash,
        size=target_size,
        source_snapshot=snapshot,
        verified_at=datetime.now(UTC).isoformat(),
    )
