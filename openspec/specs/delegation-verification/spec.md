# delegation-verification Specification

## Purpose

Reduce redundant delegation verification while binding completion to independently reviewed source and observed execution evidence through deterministic rules.

## Requirements

### Requirement: Optimized scheduling executes the required gate once
The optimized schedule SHALL perform focused checks and independent candidate review before required release checks, followed by deterministic final validation. It SHALL NOT repeat a successful gate solely because finalization is a separate phase. Explicit freshness and post-gate review requirements SHALL remain mandatory.

#### Scenario: Clean candidate completes
- **WHEN** an unchanged candidate passes focused checks, independent review, and its required release gate
- **THEN** final validation completes without a second gate or an extra model call solely to acknowledge success

#### Scenario: Review or gate requires repair
- **WHEN** pre-gate review finds a defect
- **THEN** repair and relevant focused checks obtain review acceptance before the gate
- **AND** if a gate later fails and repair changes source, the new candidate requires review and a new gate

### Requirement: New runs have one authoritative state backend
New runs SHALL persist their state, budgets, receipts, and completion bindings transactionally. Existing JSON runs SHALL continue with their original backend, counters, and schedule. No run SHALL switch backends mid-run or fall back to stale exports after a storage error. Storage/configuration changes SHALL NOT reset consumed budgets or erase historical outcomes.

#### Scenario: Legacy run resumes
- **WHEN** a pre-existing JSON run resumes
- **THEN** its original state and explicit verification obligations remain effective without importing it or resetting consumption

#### Scenario: New-run metadata is unavailable
- **WHEN** its database is corrupt, incompatible, full, or cannot be safely accessed
- **THEN** the runner blocks dependent actions without using exported JSON or creating an empty replacement state

#### Scenario: Configuration rollback
- **WHEN** prior scheduling is explicitly restored
- **THEN** current consumed budgets and evidence history remain authoritative

### Requirement: Execution outcomes publish consistently
Successful receipts, artifact references, execution outcomes, and corresponding state transitions SHALL commit together only after durable evidence validation. Attempt publication SHALL be idempotent. Budget reservation SHALL precede launching work; uncertain consumption after a crash SHALL require conservative reconciliation.

#### Scenario: Crash before success commit
- **WHEN** artifacts exist but the metadata transaction has not committed
- **THEN** no authoritative success is exposed and the unfinished run remains protected for reconciliation

#### Scenario: Crash after success commit
- **WHEN** commit succeeded before the process stopped
- **THEN** resume observes the complete outcome without duplicate publication and verifies referenced artifact integrity

### Requirement: Receipt reuse is a deterministic opt-in
Checks SHALL default to non-reusable. Reuse SHALL require the same run, matching complete measured input and check identities, sufficient coverage, observed success, valid freshness, and intact artifacts. Unknown or externally mutable dependencies SHALL require execution. Model judgments and manual acceptance flags SHALL NOT override a miss, and focused evidence SHALL NOT satisfy a full gate.

#### Scenario: Unchanged eligible check resumes
- **WHEN** all deterministic reuse conditions hold
- **THEN** resume uses the successful receipt and reports its origin and avoided execution

#### Scenario: Identity or integrity changes
- **WHEN** source, consumed ignored/untracked inputs, command, policy, coverage, toolchain, environment, freshness, or artifact integrity differs or is unknown
- **THEN** the receipt cannot satisfy the obligation and the runner reports a machine-readable reason

#### Scenario: External dependency or model override
- **WHEN** a check depends on changing external service state or a model claims an input edit is harmless
- **THEN** that claim cannot establish equivalence and the check must execute when required

### Requirement: Completion covers the delivered input manifest
Completion SHALL require accepted review and successful checks for the delivered candidate. Every declared-input change SHALL invalidate affected acceptance, including documentation, task-checkbox, and evidence-link edits. No semantic bookkeeping exemption SHALL apply. Runtime completion metadata outside execution inputs MAY be updated without changing source acceptance.

#### Scenario: Candidate changes during or after checking
- **WHEN** the gate mutates input files or concurrent edits change the verified manifest
- **THEN** completion is refused and valid review/check evidence for the delivered candidate is required

#### Scenario: Metadata-only completion
- **WHEN** completion records are written outside the declared execution inputs
- **THEN** the source manifest remains unchanged and valid evidence remains usable

### Requirement: Existing supervision and repair boundaries remain authoritative
The runner SHALL preserve existing repair, stagnation, role, and budget limits and pass relevant prior feedback into repair assignments. Status SHALL expose phase, outstanding checks, gate invocation/reuse counts, and blockers. The attached caller SHALL remain supervisor and provide approximately minute-level updates while tools permit communication.

#### Scenario: Failure repeats without progress
- **WHEN** the existing stagnation threshold is reached
- **THEN** the runner requires a changed diagnostic/repair strategy within the approved budget or reports a blocker instead of identical unbounded retries

#### Scenario: Long gate is active
- **WHEN** a gate continues beyond the update interval
- **THEN** status identifies active work and elapsed time without claiming completion or launching a second supervisor
