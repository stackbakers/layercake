# verified-imports Specification

## Purpose

Ensure that media imports produce verified, durably recorded destination copies without altering sources or overwriting existing data, including across interruptions.

## Requirements

### Requirement: Read-only diagnosis and explicit target initialization

The system SHALL separate read-only doctor checks from init-target write probes. Imports SHALL require a persisted target identity and supported exclusive staging, no-replace publication and file/directory persistence operations.

#### Scenario: Unsupported filesystem

- **WHEN** initialization finds hardlinks or required persistence operations unsupported
- **THEN** initialization fails explicitly and no successful capability result is recorded

#### Scenario: Existing target

- **WHEN** initialization encounters a valid existing target identity
- **THEN** it preserves that identity rather than replacing it

### Requirement: Source preservation and stability

The system SHALL never write, rename or delete source files. It SHALL detect source changes across hashing and copying and recheck the inventory before completing a run. Changed or unreadable sources SHALL remain unconfirmed.

#### Scenario: Changed during copying

- **WHEN** source bytes or observed source attributes change after initial hashing
- **THEN** the file is not confirmed even if its destination write completes

#### Scenario: New file during import

- **WHEN** the final source inventory contains an additional selected file
- **THEN** the job cannot report complete coverage of the current source

### Requirement: Full-content verification

The system SHALL compare a complete source SHA-256 with the copied source stream and independently read complete destination bytes after flushing. It SHALL verify the published final path before confirmation. Size, timestamps and transfer exit codes alone SHALL NOT establish success.

#### Scenario: Same-size corruption

- **WHEN** a destination byte changes without changing file size or modification time
- **THEN** verification detects the mismatch and withholds confirmation

#### Scenario: Hashing failure

- **WHEN** a full destination read fails
- **THEN** the job records a verification failure rather than a match

### Requirement: Durable no-replace publication

The system SHALL write to exclusive staging, flush file data and relevant directory entries, and publish verified content without replacing any existing destination. It SHALL treat failure of any required persistence operation as an unconfirmed result.

#### Scenario: Publication race

- **WHEN** another process creates the final path before publication
- **THEN** the importer preserves that file and rechecks equality or resolves a collision

#### Scenario: Directory synchronization failure

- **WHEN** the final name exists but its parent-directory synchronization fails
- **THEN** the importer does not mark the file confirmed

### Requirement: Freshly verified duplicate skipping

The system SHALL skip copying an existing candidate only after complete current source and target hashes agree and the target satisfies the same persistence and evidence requirements as a new copy. A database match alone SHALL NOT permit skipping.

#### Scenario: Stale database candidate

- **WHEN** a previously indexed target has changed since indexing
- **THEN** the importer does not skip or overwrite it and records the conflict

#### Scenario: Identical existing target

- **WHEN** current full hashes match
- **THEN** the source receives a current durable receipt without rewriting the media bytes

### Requirement: Durable group confirmation

The system SHALL record source-to-target mappings, full hashes, target identity and verification times in versioned target receipts and local transactional state. A group SHALL be confirmed only after every selected member and required receipt is durable. One verified target copy is sufficient.

#### Scenario: Sidecar failure

- **WHEN** a main image succeeds but an associated selected sidecar fails
- **THEN** the group is not reported as eligible for deletion

#### Scenario: Receipt failure

- **WHEN** media publication succeeds but target receipt persistence fails
- **THEN** the operation remains unconfirmed and is recoverable

### Requirement: Honest coverage reporting

The system SHALL distinguish confirmed selected files, unknown/excluded inventory, incomplete inventory and medium removal state. Unknown or excluded files SHALL prevent an unqualified whole-card backup claim.

#### Scenario: Media complete with unknown entries

- **WHEN** all selected media are confirmed but unknown files remain
- **THEN** the report states selected-media success with unresolved coverage, not whole-card success

### Requirement: Recoverable non-transactional boundaries

The system SHALL reconcile source, target files, target receipts and local journal on resume. It SHALL not assume a failed acknowledgement means no operation occurred, and SHALL fully reverify reused completed files. Partial file transfers SHALL restart from the beginning.

#### Scenario: Crash after publication

- **WHEN** the process dies after publishing a file but before local confirmation
- **THEN** resume inspects and fully verifies the final file before confirming or recopying

#### Scenario: Crash after target receipt

- **WHEN** the receipt is durable but the local transaction did not commit
- **THEN** resume reconciles the receipt and current file without creating an unchecked duplicate

#### Scenario: Interrupted staging

- **WHEN** a partial staging file exists after interruption
- **THEN** resume does not append blindly and starts a fresh complete transfer

### Requirement: Bounded isolated failures

The system SHALL bound memory use, permit independent files to continue after an individual failure and keep the affected job incomplete. Automatic retries SHALL apply only to classified transient errors; integrity mismatches SHALL remain visible.

#### Scenario: One file unreadable

- **WHEN** one source read fails while unrelated files are readable
- **THEN** unrelated files can finish while the failed file and job remain incomplete

### Requirement: Safe staging cleanup

The system SHALL remove only temporary artifacts proven to belong to its current or explicitly reconciled job. It SHALL never remove an unrelated target file or another live job's staging data.

#### Scenario: Unrecognized staging directory

- **WHEN** a staging directory has no matching ownership record
- **THEN** automatic cleanup leaves it untouched and reports it

### Requirement: Stable command results

The system SHALL expose init-target, doctor, import, status and resume with versioned JSON results and explicit failure exit codes. Status SHALL identify historical verification time rather than imply a new audit.

#### Scenario: Status read

- **WHEN** status displays a previously confirmed job
- **THEN** it shows when verification occurred without asserting that current bytes were rechecked

#### Scenario: Safety weakening option

- **WHEN** configuration attempts to disable required hashing or overwrite protection
- **THEN** configuration is rejected
