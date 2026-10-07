# Design

## Context

Requires implemented and verified plan-media-import. Read its media-import-planning delta/main spec before applying. The planned scanner supplies complete inventory, groups and deterministic paths; no transfer engine or durable import journal exists yet. This change owns the safety contract consumed by all later targets.

## Goals / Non-Goals

**Goals:** Make copying, persistence, evidence and recovery one indivisible feature, with one verified destination copy sufficient for confirmation.

**Non-Goals:** Automatic source deletion, arbitrary filesystems without required guarantees, hostile-server protection, archive-wide audit commands or device services.

## Decisions

### Backend and ownership contracts

Define TargetBackend operations probe, stat, list_entries, read_receipts, create_staging, write, flush, hash, publish_no_replace, write_receipt and cleanup_owned_staging. list_entries/read_receipts support later indexing/recovery without changing transfer semantics. Hash returns full SHA-256, byte count and before/after object attributes; errors are explicit. Backend paths are root-relative data, never shell fragments.

init-target explicitly creates .mdma/target.json containing schema version and random target UUID plus private staging/receipt directories. Existing identity is retained. Write probes validate exclusive create, same-filesystem hardlink publication and required synchronization; only probe-owned files are removed. doctor is read-only and cannot claim a write probe succeeded when it did not run. The local backend rejects detected network filesystems, including NFS and SSHFS, from its first release: mounting a remote archive must not silently bypass a future remote verification backend. Capability checks apply to the actual target filesystem, not merely its containing pathname.

Use a single local advisory source claim keyed by the canonical source descriptor and mount/device identity, shared by CLI workers and the later device layer. Claims live under XDG_RUNTIME_DIR; acquire before opening source media and hold until all workers exit. Distinct source jobs may coexist; publication protects destination collisions without relying on a global target lock.

### Transfer and persistence protocol

For every selected file: capture source attributes, hash the entire source, compare attributes; copy to an exclusive per-attempt staging file while hashing the source stream again; compare both hashes and source attributes. Default buffer 8 MiB, one worker per source, bounded configurable concurrency across sources. Preserve source modification time on the destination, apply configured destination mode (default 0644) before flushing; source content and metadata are untouched.

Staging lives under .mdma/staging/<job-uuid>/<attempt-uuid> on the same filesystem as final files. Directory creation uses no-follow, root-bound operations; nested target filesystems are rejected if publication cannot remain on one filesystem. Use os.fsync on files and affected directories, including new ancestor entries. A flush failure always prevents confirmation.

Hash the staged file after closing/flushing, publish with os.link using no replacement and no symlink following, flush directory entries, and reopen/hash the final path. This extra final read favors assurance over throughput. Existing candidates require current full source and target hashes plus persistence/evidence checks; they are never trusted from stat tuples or index entries alone. If publication races, compare the winner, otherwise allocate the planner's collision suffix and record the updated mapping before continuing.

Trusted storage and exclusive ownership of archive directory structure are assumptions. mdma handles competing file creators without overwriting, but does not promise correctness against an adversary concurrently replacing directory ancestors or a server/hardware stack lying about fsync. A fresh read may still use OS caches; no direct-I/O or physical-media proof is claimed. SHA-256 verifies copied bytes, not whether the original image was semantically valid.

### Journal and receipt ordering

State resides only on local storage under $XDG_STATE_HOME/mdma (fallback ~/.local/state/mdma). Use SQLite, WAL, foreign_keys=ON and synchronous=FULL; refuse an NFS state directory. Version migrations are transactional and reject newer unknown schemas.

Tables cover targets, jobs, inventory_entries, groups, transfers, receipts and audit observations. Store effective configuration and source descriptor with each job. File state sequence: inventoried -> hashed -> transferred -> verified -> published -> confirmed, plus interrupted/failed/unresolved. ProgressEvent v1 includes job_id, monotonic sequence, phase, file counters, transferred_bytes, verified_bytes, nullable totals, issues and outcome; serialize as JSON for CLI and later workers.

After every group member's final content and persistence pass, write an immutable JSON receipt under .mdma/receipts/<job>/<group>/<attempt>.json using the same staged/verified/no-replace durability process. A receipt includes schema_version, job/group IDs, target UUID, effective configuration, source descriptor, original byte paths, every selected group member, destination paths, sizes, SHA-256 values and verification time. It records historical evidence, not a permanent promise of validity. Read back and validate the receipt before committing local confirmation. There is no distributed transaction: a target receipt may exist before the matching local transaction.

One confirmed target copy is enough. A media group is confirmed only as a whole. Individually copied members remain visible as partial progress but cannot provide group deletion eligibility. Unknown/excluded inventory does not block independent selected-file confirmation, but blocks whole-card coverage. Final inventory changes mark the job incomplete without erasing historical per-file evidence.

### Recovery and cleanup

resume JOB uses the saved plan/configuration, not current mutable profile defaults. Recheck current source identity and hashes. Inspect final files and receipts first, then reconcile local state. Reverify every reused source and destination. A published file without receipt can be completed only after those checks. A receipt without local state becomes a candidate, not unchecked confirmation.

Partial transfers restart with a fresh attempt directory; do not append unverified data. Never reuse or delete staging still owned by an active worker. Cleanup is limited to proven job-owned regular files/directories and never follows links or recursively removes unidentified content. Uncertain ownership is reported for explicit recovery.

Transient transport errors introduced by later backends use at most three retries with delays 2, 5 and 15 seconds. Integrity mismatches are not automatically retried. Continue independent groups where possible, retaining a failed/incomplete job result. Cancellation remains pending until workers are stopped.

### CLI and validation

Implement init-target, doctor, import, status and resume. Reuse the planner's JSON/exit-code convention. status is a historical report with last_verified_at; it does not silently run an audit or advertise present deletion eligibility. Configurable limits cannot disable full hashes, no-overwrite publication or durable receipts.

Use backend contract tests plus fault injection at every persistent boundary: staging creation, write, each fsync, publication, receipt publication and SQLite commit. Include same-size/mtime corruption, source changes, full disks, partial writes, racing importers and process death. VM power-loss tests supplement process-kill tests before safety acceptance.

## Risks / Trade-offs

- Multiple full reads cost time -> expose real phases and bounded resource use, never weaken checks silently.
- Directory fsync/hardlinks unsupported -> fail initialization; no unsafe rename fallback.
- File visible before receipt confirmed -> document partial publication and reconcile, never label it confirmed prematurely.
- Local and target state diverge on crash -> target-first evidence and idempotent revalidation close each boundary.

## Migration Plan

Require explicit target initialization before real writes. Existing media remain untouched and can be adopted only by fresh hash comparison. Retain old-format archives; archive-wide discovery is change 3. Rollback disables imports but preserves all media and receipts; never downgrade or delete state automatically.
