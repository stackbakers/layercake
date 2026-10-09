# Design

## Context

Requires implemented verify-local-imports and its verified-imports contract. The shared backend already supplies listing, hashes and receipt reads; receipts retain original paths and group membership. No existing archive should be renamed to adopt the new importer.

## Goals / Non-Goals

**Goals:** Make indexes useful without making them trusted, and separate historical import evidence from current source deletion eligibility.

**Non-Goals:** Deleting originals, repairing corrupt archive content automatically, a general photo catalog or a second transfer protocol.

## Decisions

### Index and audit interfaces

Add index-target --profile NAME, verify JOB [--profile NAME] [--recover-state], and eligible SOURCE --profile NAME, all with --json. Retain the shared exit-code convention. index-target enumerates archive content through TargetBackend, excludes the internal .mdma namespace, hashes all regular media/known sidecar candidates and reports unreadable/unsupported entries. It updates only the local target-scoped content index and never creates capture receipts by itself.

Index key is target UUID plus full hash and byte size; retain every matching path rather than choose a global canonical file. Candidates are ordered by byte path for deterministic lookup. A path/stat tuple can avoid unnecessary metadata parsing but can never bypass content verification. Import prefers its planned path, then recorded receipt/index candidates that satisfy current verification. Preserving existing archive names takes precedence over imposing newly planned names on adopted files; receipts retain group relationships.

### Fresh eligibility

verify reads each complete current target file for the selected job and validates target identity and content against receipts. It writes local audit observations and invalidates current confirmation on failures without rewriting immutable historical receipts.

eligible inventories the current source and selected groups, recovers mappings if necessary, hashes source files and each candidate target anew, and checks source/target stability during the audit. Before approving a current target it repeats the backend's required file/directory persistence operations; an old receipt cannot prove durability of a subsequently replaced, byte-identical file. It requires one matching durable import receipt for every selected group member. An index-only match is not enough: import must first adopt it through the normal receipt protocol. Additional or changed sidecars require a new import receipt covering the current group before eligibility can be returned.

Results contain eligible, ineligible and unresolved source paths with reasons, full hashes, target identity/path, checked_at and coverage flags. Unknown/excluded source entries remain outstanding. Eligibility is an observation at checked_at, not a lock on the future; the command neither deletes files nor guarantees that later archive edits cannot invalidate the result. Source claims prevent competing mdma source operations during eligible.

### Receipt recovery

With --recover-state, verify can locate a known job UUID from the configured target when local state is lost. eligible similarly loads relevant target receipt mappings when they are missing locally. Validate schema, identity, path confinement, member completeness and expected value types before importing historical records. Reject unsupported versions and malformed receipts; never execute or render their contents as code. Recovered configuration is historical data, not an instruction to select a different server or run commands.

Recover candidates into transactional local state and reverify current bytes. Overlapping receipts remain history; current failed audit observations override an earlier success in status/eligibility views. Changed configuration does not reinterpret a recorded path: resolve using the configured target identity and stored root-relative mappings.

### Tests and environment

Use local backend fixtures, generated corruption that preserves size/mtime, replaced source paths, missing group members, false target identities and lost SQLite state. Provide private fixture discovery through an explicit local path without copying private media into the repository. No new runtime library or server dependency is needed.

## Risks / Trade-offs

- Whole-archive hashing is expensive -> make indexing explicit and stream with bounded memory.
- Mutable files after audit -> show check time and never present historical results as a current guarantee.
- Receipts are damaged or forged -> validate structure and rehash current bytes; do not claim resistance to a malicious trusted server.
- Duplicate content appears under unrelated archive names -> retain mappings without renaming and verify every candidate before use.

## Migration Plan

Offer index-target for old archives, then normal import to adopt matching content with receipts. Add local schema tables/migrations transactionally without changing prior receipts. Rollback preserves media and all evidence; older binaries reject unknown newer database schemas rather than reinterpret them.
