# Tasks

Implement sequentially in the template repository. Each group includes focused tests and its documentation. Deferred features in the proposal are not implementation obligations.

## 1. Minimal new-run persistence and compatibility

- [ ] 1.1 Add a private SQLite store for new-run state, budget reservations, review bindings, receipts, and deletion intents using short transactions, schema checks, constraints, and rollback-journal/FULL durability; test atomic state updates, stale revisions, failed budget reservations, and storage errors without resets.
- [ ] 1.2 Route entry points by immutable run-backend markers and keep existing JSON runs unchanged; test legacy resume, preserved counters/schedules, missing or corrupt SQLite state without JSON fallback, and configuration rollback without history rewind.
- [ ] 1.3 Implement durable run-local attempt evidence followed by transactional outcome/receipt/stage publication; inject failures before and after commit and verify idempotency, protected unfinished attempts, artifact hashes, and conservative budget reconciliation. Document local storage assumptions, backend selection, backup/recovery, and unsupported older binaries; verify examples with fixtures.

## 2. Deliver the optimized success path

- [ ] 2.1 Add explicit optimized schedule selection for new runs while preserving existing configurations and freshness obligations; verify configuration validation and unchanged legacy execution and document profile selection.
- [ ] 2.2 Route focused checks, candidate review, required gate, and final validation through existing states; test exactly one full gate on a clean run, review repair before gate execution, and a new reviewed gate after source repair. Preserve required post-gate reviews and fresh executions.
- [ ] 2.3 Reuse existing repair/stagnation feedback and progress infrastructure; add gate counts, reuse counts, and outstanding obligations. Verify bounded repeated failure handling, existing budgets, and attached supervision without another supervisor; update prompts/docs accordingly.

## 3. Narrow same-run reuse

- [ ] 3.1 Add explicit non-reusable-by-default policy and canonical whole-input keys from approved executor measurements; test command/config/policy/toolchain/environment changes, consumed ignored/untracked files, external or secret-dependent unknown inputs, coverage mismatches, and conservative freshness failures.
- [ ] 3.2 Implement deterministic receipt acceptance on resume and final validation; test matching eligible reuse, corrupt/missing artifacts, attempted model override, concurrent/gate-produced source mutation, and checkbox/evidence-link invalidation. Document metadata-only completion and the absence of leases, semantic exemptions, and affected-input closures.

## 4. Whole-run retention

- [ ] 4.1 Add run-level accounting and eligibility with defaults retaining two successful and five explicitly finalized unsuccessful eligible runs; test pins, active/orphaned processes, pending imports/recovery, legacy/unknown protection, independent identical artifacts, hard links, and database/journal/backup accounting. Document finalization and deletion consequences.
- [ ] 4.2 Implement repository-lock-coordinated deletion intents outside target directories, safe whole-run deletion, and recovery; test interrupted deletion, path/symlink replacement, failed intent commits, blocked readers/resume, and external maintenance reporting busy. Keep a compact audit and reject reuse/resume of deleted runs.
- [ ] 4.3 Add CLI preview and lifecycle-boundary hooks with pre-allocation reserve checks; test mutation-free preview, required recovery reported without mutation, one sweep before blocking, explicit resume after restored space, and active-check disk exhaustion. Document the configurable reserve and external-cache/long-check cleanup exclusions.

## 5. Integrated acceptance

- [ ] 5.1 Run fixture scenarios covering clean success, repair, unchanged resume, invalidation, legacy operation, publication crashes, cleanup interruption, and insufficient space; retain a scenario-to-result report with exact gate counts.
- [ ] 5.2 Complete independent review of scheduling, deterministic acceptance, backend authority, transaction/file boundaries, and deletion protections; resolve findings with targeted regression tests.
- [ ] 5.3 Run the documented template Python regression suite once on the finished candidate, validate the final diff and documentation, and record limitations and scenario coverage. No application release gate, live migration, shared-cache framework, or external maintenance adapter is required.
