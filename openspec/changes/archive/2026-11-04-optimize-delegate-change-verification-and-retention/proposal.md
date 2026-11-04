# Proposal

## Why

The delegation runner can execute the same expensive check package in several phases without a changed candidate. Worker artifacts also accumulate. The first version should remove redundant verification and reclaim safely disposable completed runs without introducing a general cache or resource-management framework.

## What Changes

- Add an explicit optimized schedule: implementation and focused checks, independent candidate review, one required release execution, then deterministic final validation. Legacy runs retain their existing schedule.
- Use a private SQLite database for new-run state and receipts, with one authoritative backend per run. Existing JSON runs finish on their original backend; no live migration is implemented.
- Permit same-run receipt reuse only for explicitly eligible checks with fully measured inputs and environment. Unknown or externally mutable dependencies require execution. Models cannot override acceptance.
- Keep evidence in private run/attempt directories, with checksums in receipts. No shared artifact store, deduplication, or relocation is needed.
- Reclaim whole, explicitly completed, unprotected SQLite runs at lifecycle boundaries or through a maintenance CLI. Protect active, pinned, recoverable, legacy, and unknown data. Block allocations when safe cleanup cannot restore the configured free-space reserve.
- Preserve existing budgets, repair limits, and progress reporting; add concise gate-count, reuse, and retention diagnostics.

## Capabilities

### New Capabilities

- `delegation-verification`: Efficient scheduling, transactional run evidence, deterministic same-run reuse, and legacy compatibility.
- `delegation-resource-retention`: Run-level ownership, protected cleanup, and bounded disk-pressure handling.

### Modified Capabilities

None. These capabilities add contracts to the template's existing delegation implementation.

## Impact

Implementation is confined to `.agents/skills/delegate-change/`, its Python tests, and relevant template documentation. Python's existing `sqlite3` module supplies storage; no service or build-system migration is introduced.

## Deferred Scope

Live migration of existing runs, semantic bookkeeping exemptions, shared dependency caches, cross-run artifact deduplication, artifact relocation, per-artifact reader pins, external cleanup adapters, service leases, generic environment epochs, and periodic cleanup during active checks are excluded from this version. They require separate evidence of need and a subsequent change.
