# Proposal

## Why

Historical receipts and archive indexes can become stale when files move, disappear or change. Users need fresh audits and deletion eligibility based on current source and destination bytes, including existing archives.

## What Changes

- Add `index-target`, `verify JOB` and `eligible SOURCE --profile NAME`.
- Build a content index without renaming media; treat indexed entries only as candidates requiring fresh verification.
- Recover local mappings from versioned target receipts and distinguish historical results from current observations.
- Invalidate eligibility when source, destination, group membership or required evidence cannot be confirmed.

## Capabilities

### New Capabilities

- `archive-audit`: Archive indexing, fresh integrity audits, receipt recovery and per-source deletion eligibility.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

Read/audit paths through the shared backend and journal; machine-readable audit results and corruption tests. No source deletion/formatting, archive relocation, media editing or alternative transfer engine.

Implementation prerequisites: `verify-local-imports`. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
