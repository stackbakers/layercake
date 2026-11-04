# delegation-resource-retention Specification

## Purpose

Reclaim whole completed delegation runs with conservative ownership and recovery protection, using a small serialized maintenance model.

## Requirements

### Requirement: Artifacts belong to a single run
Evidence SHALL remain in private run/attempt directories with integrity hashes in receipts. Version 1 SHALL NOT share, deduplicate, or relocate artifacts across runs. A retained run SHALL retain all evidence required by its completion records.

#### Scenario: Two runs produce identical reports
- **WHEN** their report bytes match
- **THEN** each run still owns its independent artifact and deleting one run cannot invalidate the other

### Requirement: Only finalized unprotected new-format runs are eligible
Maintenance SHALL delete only whole SQLite-backed run directories with verified ownership, explicit completion, terminated processes, and no pin, pending import, or recovery obligation. Active, recoverable, legacy, and unknown data SHALL remain protected. Failure alone SHALL NOT imply disposability. Deleted runs SHALL be unavailable for resume and receipt reuse.

#### Scenario: Failed worker retains a candidate
- **WHEN** a failed run has unimported or unresolved work
- **THEN** cleanup protects the whole run and reports the reason

#### Scenario: Completed run exceeds retention
- **WHEN** an explicitly finalized unprotected run falls outside configured retention
- **THEN** its whole directory may be reclaimed, preserving a compact deletion audit outside it

### Requirement: Maintenance is serialized with execution
The runner SHALL consider cleanup at startup/resume, phase completion, termination, and before expensive allocation. An explicit CLI SHALL support read-only preview and cleanup. External cleanup SHALL skip a repository whose execution lock is held. Artifact readers SHALL coordinate through the same lock. Version 1 SHALL NOT perform periodic deletion during an active check.

#### Scenario: External maintenance meets an active runner
- **WHEN** the CLI cannot acquire the repository lock
- **THEN** it reports skipped/busy without modifying resources

#### Scenario: Preview needs initialization or recovery
- **WHEN** a safe read-only view cannot be obtained without changing storage
- **THEN** preview reports that limitation without initialization, migration, recovery, or deletion

### Requirement: Run deletion is recoverable and identity checked
Deletion intent and run unavailability SHALL be persisted before filesystem deletion. The intent SHALL survive outside the target directory. Deletion SHALL retain the repository lock, avoid long database transactions, and revalidate ownership and safe paths. Recovery SHALL NOT delete replacement resources or claim that database rollback restored files.

#### Scenario: Deletion is interrupted
- **WHEN** only part of a run directory was removed
- **THEN** recovery reconciles the same owned target idempotently before permitting affected operations and records only observed results

#### Scenario: Path is replaced
- **WHEN** a symlink or different resource occupies the recorded target
- **THEN** cleanup leaves the replacement untouched and reports the identity mismatch

#### Scenario: Deletion intent cannot commit
- **WHEN** metadata storage rejects the intent
- **THEN** no filesystem deletion begins

### Requirement: Accounting and reserve checks bound allocation
Status SHALL distinguish evidence, recoverable work, and cache usage, including protected database/recovery storage. Moving data SHALL NOT count as reclamation. Before expensive allocation, the runner SHALL check the destination filesystem reserve, attempt at most one safe cleanup sweep, and block if insufficient space remains. External/shared caches SHALL remain outside deletion scope.

#### Scenario: Eligible completed runs restore reserve
- **WHEN** whole-run cleanup restores the configured free space
- **THEN** the runner records measured reclamation and continues the pending allocation

#### Scenario: Only protected data remains
- **WHEN** safe cleanup cannot restore the reserve
- **THEN** the runner reports free bytes, required reserve, and protected usage without an automatic expensive retry loop

#### Scenario: Active check exhausts storage
- **WHEN** disk space is exhausted while a check runs
- **THEN** the runner reports failure and retains recoverable state without deleting active evidence

#### Scenario: Shared or external cache consumes storage
- **WHEN** it lies outside eligible run directories
- **THEN** status reports the limitation and maintenance performs no external deletion
