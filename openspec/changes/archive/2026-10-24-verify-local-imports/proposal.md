# Proposal

## Why

A filename or successful copy command does not establish that source data reached durable destination storage. Local imports need one coherent safety protocol covering verification, non-overwriting publication, receipts and crash recovery.

## What Changes

- Implement the target backend contract and a local backend with exclusive staging, full SHA-256 comparisons, file/directory persistence and atomic no-replace publication.
- Add local SQLite journaling, immutable target receipts and source/group confirmation rules.
- Expose `init-target`, `doctor`, real `import`, `status` and `resume`; reconcile interrupted operations before retrying.
- Skip existing data only after a fresh full-content comparison. Never change or delete source files.
- Require one verified target copy; report unknown inventory separately from a completed selected-media import.

## Capabilities

### New Capabilities

- `verified-imports`: Verified copy lifecycle, target identity, durable evidence and recoverable local imports.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

Transfer engine, local target storage, SQLite state and fault-injection tests. This is the shared safety contract for later remote targets. No archive-wide indexing, live deletion list, remote backend or device automation.

Implementation prerequisites: `plan-media-import`. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
