# Design

## Context

See [proposal.md](proposal.md). The existing runner has an exclusive repository lock, process identity checks, source manifests, durable per-attempt evidence, budgets, and repair limits. CHECK, PRE_FINAL_CHECK, and FINAL_VERIFY can repeat configured checks. JSON run state and receipt publication currently do not share a transaction boundary.

## Goals / Non-Goals

**Goals:** One full gate on the normal optimized success path, deterministic acceptance, recoverable new-run state, safe reclamation of completed runs, and unchanged semantics for existing runs.

**Non-Goals:** A general build cache, resource broker, new supervisor, live backend migration, deduplication, or concurrent fine-grained garbage collection. Deferred features are listed in the proposal and are not acceptance obligations for this version.

## Decisions

### 1. Scheduling supplies the main optimization

For newly configured optimized runs use:

```text
implement -> focused checks -> independent candidate review
          -> required release checks -> deterministic final validation -> complete
```

Review/test findings reopen repair, focused checks, and independent review. A gate failure requiring source repair then requires a new gate. Review receives the original assignment, full candidate diff, focused evidence, and remaining obligations. It approves source before execution; final validation binds that review to actual successful execution evidence. Explicit post-gate review or freshness requirements remain mandatory.

Reuse existing states with profile guards. Do not execute the release gate again merely because finalization is a separate state. Same-run reuse on resume is an additional optimization, not the reason a clean uninterrupted run performs its gate only once. Preserve the existing repair limits, stagnation mechanism, and budget accounting; pass existing feedback and check results into repairs rather than building a new normalized finding framework. Status adds gate invocation/reuse counts and outstanding checks to existing progress reporting. The attached caller remains supervisor.

### 2. One authoritative backend per run

Use one private SQLite database outside the deletable run directories, under the resolved Git-common-dir `agent-delivery` root. It holds new-run state, approved config snapshots, consumed/reserved budgets, review bindings, receipts, and run-deletion intents. A run's validated state may remain a structured JSON payload in its database row; normalize only fields requiring indexed lookup or constraints. JSON exports are diagnostic, never authoritative. Dialog storage remains unchanged.

Use short explicit transactions, schema-version checks, foreign keys enabled on every connection, unique execution identities, and expected-revision checks. Retain the repository/process lock to serialize execution and maintenance. Do not hold SQL transactions across worker execution, checks, copies, or deletion. Reserve budget durably before launching an attempt; reconcile uncertain attempts conservatively after crashes without silently refunding usage.

Use SQLite's rollback-journal mode with full synchronous durability initially: the coarse repository lock does not require concurrent metadata writers or WAL machinery. Support documented local filesystems with reliable locking and durability; reject known unsupported or unestablished configurations rather than promising to prove hardware durability at runtime. Corruption, unknown schemas, full disks, and persistent lock errors block dependent actions without resetting state. Use the SQLite backup API for consistent backups. Preview uses read-only access and reports required recovery/initialization instead of performing it.

New runs use SQLite. Existing runs continue through the legacy JSON backend with their original counters, schedule, and evidence. Persist an immutable backend marker with each new run so a missing database cannot be confused with a legacy run. Entry points resolve the backend before loading state; never fall back to JSON for a known SQLite run. No import, dual writing, or mid-run backend switch. Older binaries are unsupported for SQLite runs. Configuration selection for a new run does not reset or transfer an existing run's consumed budget. Restoring a configuration never restores historical runtime state.

### 3. Keep artifact ownership local to each run

Keep immutable attempt evidence under `runs/<run>/attempts/<attempt>/` (or the equivalent existing evidence layout). Store relative paths and byte hashes in receipts; no sharing or deduplication between runs. A retained run owns all its artifacts, so retention needs no cross-run reference graph or relocation protocol.

Before execution, persist the attempt identity and budget reservation. Write and validate its evidence, flush files and containing directories, then commit its successful receipt, execution outcome, and corresponding state transition together. Unique attempt identities make publication idempotent. A crash before commit leaves no authoritative success; unfinished attempts and their files remain protected for reconciliation. A crash after commit exposes the whole transition. Missing or altered artifacts invalidate reuse even after a successful commit. SQL rollback never restores external files.

### 4. Use a narrow executable reuse predicate

Default checks to non-reusable. Opt-in requires a deterministic check with a complete measured execution boundary: source manifest, full check definition, exact required coverage, policy version, toolchain/dependency identity, and relevant environment. Use whole-input hashing; do not implement affected-input closures or semantic exceptions. Dirty/untracked deliverables and consumed ignored files must be captured. Unknown dependencies make the check non-reusable. Existing source enumeration alone is not proof that all execution inputs are captured.

Store a canonical key and machine-readable miss reasons. A receipt satisfies an obligation only for the same run, exact matching key, successful observed execution, validated coverage, intact artifacts, and configured freshness. A focused check never satisfies a full gate. Checks depending on changing external services, secret-dependent state, or unknown toolchains rerun; no lease/epoch framework is added. An explicit fresh-phase requirement or maximum age is enforced conservatively, including clock uncertainty. Executor measurements and trusted process outcomes establish facts; model reports alone cannot establish success or override a miss. Policy changes themselves invalidate the key.

Complete source edits before the gate and compare manifests before/after execution and at completion. Every input change invalidates acceptance, including checkbox, documentation, and evidence-link edits. Completion records live in private runtime metadata outside check inputs. A check consuming that metadata must include it in its inputs or remain non-reusable. No entire planning directory is excluded to save a cache hit. Gate-produced input mutation fails verification.

### 5. Coarse retention avoids fine-grained claims

The cleanup unit is an entire new-format run directory. A run is eligible only after explicit completion and verified process termination, with no pin, pending import, unresolved recovery, or other active dependency. A failure status alone does not declare work disposable. Legacy and unknown runs remain protected in version 1. Completed results outside retention may lose their full artifacts; no promise is made to retain reusable receipts for deleted runs. Keep a compact deletion audit in the database and mark such runs unavailable for resume/reuse.

Retain by default the latest two successful and five explicitly finalized unsuccessful eligible runs. The active run is protected in its entirety. Count evidence, recoverable work, and disposable run-local cache usage separately for reporting; only whole-run deletion reclaims space. External/shared caches are reported as outside scope and never deleted. Count allocated storage where available and avoid double-counting hard links. Include the database, journal, and required backups in accounting but do not delete them as run artifacts.

The runner invokes bounded cleanup on startup/resume, phase completion, termination, and before costly allocations while it owns the repository lock. The explicit maintenance CLI acquires the same lock non-blockingly and reports skipped/busy if a runner owns it. No timer or cleanup runs during a long check in version 1. Read operations that need run files use the same lock or report busy; metadata-only status may read committed database state. This deliberately trades concurrent artifact access and immediate reclamation for a smaller synchronization model.

Under the lock, validate eligibility, canonical path, ownership, and stable directory identity. Commit a deletion intent and mark the run unavailable before touching its directory. Delete outside the SQL transaction while retaining the repository lock, then record observed completion and measured reclamation. On crash, reconcile the persisted intent before allowing affected operations; retry only the same owned target. Missing files are handled idempotently, and a replacement resource at the old path is never deleted. Use safe path operations to reject symlink/path replacement. Preserve the intent outside the directory being removed. This single run-level protocol replaces publication reservations and reader pins per artifact: the whole unfinished run is protected.

Before an expensive allocation check the free-space reserve on its destination filesystem. Default reserve is `max(10 GiB, 10% of capacity)`, configurable with visible values; small filesystems need an explicit suitable setting. Attempt one eligible cleanup sweep and remeasure. If insufficient, persist a disk-pressure blocker and do not launch the allocation. No automatic expensive retry loop; explicit resume rechecks space. No separate hysteresis/pressure-episode framework is needed. A growing active check may still exhaust disk: report the storage error and retain its recovery state rather than deleting active evidence.

## Risks / Trade-offs

- Incomplete input identity could yield stale results → non-reuse by default; opt-in measured boundaries and mutation tests.
- Whole-run protection may leave little reclaimable space → show protected usage and block allocation; fine-grained eviction is deferred.
- Large deletions hold the repository lock → bound selected work, make interruptions recoverable, and accept busy responses rather than adding parallel reclamation.
- Legacy runs remain on disk → report them as protected; finish them with existing semantics, without silently resetting budgets or migrating data.
- SQLite and files have different commit boundaries → durable evidence before success publication and durable deletion intent before deletion.

## Rollout and Verification

1. Add the new-run backend and explicit schedule selection while retaining the legacy reader/executor. Existing configs preserve their schedule; new generated configs use the optimized schedule. Never weaken configured required checks or freshness implicitly.
2. Implement transactional outcomes and the optimized success path before extending reuse. Test clean execution with exactly one gate, review repair before a gate, and source repair after a failed gate.
3. Add conservative opt-in reuse and whole-run cleanup. Test key mutations, crash boundaries, lock contention, directory replacement, and blocked allocation.
4. Document filesystem assumptions, eligibility, legacy behavior, and deferred scope. Configuration rollback changes future scheduling or an explicitly validated current config without rewinding runtime history. Database restore is offline disaster recovery requiring external-state reconciliation, not routine rollback.
5. Review after focused tests, then run the documented template regression suite on the final candidate. No application-specific release gate is required.
