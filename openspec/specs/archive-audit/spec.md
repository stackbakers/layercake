# archive-audit Specification

## Purpose

Allow users to inspect existing archives, refresh integrity evidence and obtain current, per-file deletion eligibility without changing source or archive media.

## Requirements

### Requirement: Non-mutating archive indexing

The system SHALL provide index-target to enumerate and completely hash archive media without renaming, modifying or deleting archive content. Index entries SHALL identify the target and observed path and serve only as verification candidates.

#### Scenario: Existing legacy archive

- **WHEN** index-target scans media named by the shell importer
- **THEN** it records content candidates without changing any media paths

#### Scenario: Unstable index input

- **WHEN** a target file changes while it is indexed
- **THEN** that entry is reported as unstable and is not a trusted match

### Requirement: Independent current target audit

The system SHALL provide verify JOB to read complete current destination files and compare them to recorded full hashes and target identity. Missing, unreadable or mismatching files SHALL be reported separately and invalidate current confirmation.

#### Scenario: Unchanged attributes but changed content

- **WHEN** a recorded destination changes bytes while retaining size and mtime
- **THEN** verify reports an integrity mismatch

#### Scenario: Wrong target identity

- **WHEN** a configured path now refers to a different target
- **THEN** verify rejects the mapping instead of approving similarly named files

### Requirement: Fresh per-source deletion eligibility

The system SHALL provide eligible SOURCE --profile NAME to compare current full source and target hashes, confirm current target persistence and validate durable evidence. It SHALL return eligible paths only for completely verified groups and include the check time. It SHALL perform no deletion.

#### Scenario: Incomplete group

- **WHEN** an image matches but its selected sidecar has no verified copy
- **THEN** neither group member is offered as eligible

#### Scenario: Historical success without current target access

- **WHEN** old receipts exist but the target is unavailable
- **THEN** no affected source path is offered as currently eligible

#### Scenario: Reused card path

- **WHEN** a different image now occupies a previously imported source path
- **THEN** the prior receipt alone does not make the replacement eligible

#### Scenario: Replaced target lacks persistence confirmation

- **WHEN** a target was replaced with identical bytes but current synchronization fails
- **THEN** the old receipt and matching hash do not grant current eligibility

### Requirement: Receipt-based state recovery

The system SHALL reconstruct candidate mappings from supported, well-formed target receipts when local state is missing. Imported receipt records SHALL remain historical candidates until current content is reverified.

#### Scenario: Lost local state

- **WHEN** local state is absent but valid target receipts remain
- **THEN** audit commands can recover mappings and require fresh verification

#### Scenario: Malformed receipt

- **WHEN** a receipt has invalid fields, unsafe paths or an unsupported schema version
- **THEN** it is reported and is not silently trusted or executed

### Requirement: Index candidates are not safety evidence

The system SHALL re-read a candidate target before using an index hit for skipping or eligibility, even if index size and time attributes still match.

#### Scenario: Stale content index

- **WHEN** an index maps a source hash to a now-corrupt target
- **THEN** the fresh comparison rejects that candidate

### Requirement: Explicit audit scope and history

The system SHALL distinguish historical verification, current audit results and unbacked unknown/excluded source entries. Per-file eligibility SHALL NOT imply that formatting the whole card is safe.

#### Scenario: Unknown non-media on card

- **WHEN** all selected media pass eligible but unknown files remain
- **THEN** the output lists eligible media and outstanding coverage separately
