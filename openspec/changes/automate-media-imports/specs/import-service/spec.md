# Spec Delta

## Purpose

Orchestrate explicitly configured media imports in a user session and expose durable, truthful job control and progress independently of any desktop indicator.

## ADDED Requirements

### Requirement: Opt-in configured automation

The system SHALL provide a user-session daemon with automatic imports disabled until explicitly enabled. Only sources matching one unambiguous configured automatic profile SHALL trigger a job.

#### Scenario: Unknown USB device

- **WHEN** an unconfigured device is connected
- **THEN** the daemon does not start an import

#### Scenario: Ambiguous profile selection

- **WHEN** two enabled profiles match the same medium
- **THEN** the daemon reports ambiguity and starts neither automatically

### Requirement: Coalesced discovery and startup handling

The daemon SHALL detect already present media at startup and coalesce repeated device/mount events into at most one active job per source. A completed unchanged insertion SHALL not retrigger endlessly.

#### Scenario: Repeated hotplug events

- **WHEN** several events describe one inserted card
- **THEN** only one import is scheduled

#### Scenario: Service starts after insertion

- **WHEN** a configured card is already present when the daemon starts
- **THEN** it is discovered and evaluated once

### Requirement: Shared durable job engine

The daemon SHALL run the verified import engine and source-ownership protocol rather than maintain separate copy rules. Restarted services SHALL reconcile durable state and active workers before allowing resume.

#### Scenario: Daemon restart during import

- **WHEN** the service restarts with an interrupted job or surviving worker
- **THEN** it reconciles ownership and state before starting another job

### Requirement: Versioned session control interface

The daemon SHALL expose org.mdma.Importer1 on the session bus with ListDevices, ListJobs, GetJob, StartImport, Cancel, Resume and Eject, plus versioned snapshots and progress signals. Invalid, unsupported or stale requests SHALL return explicit errors.

#### Scenario: UI reconnect

- **WHEN** a client reconnects after missing progress signals
- **THEN** it can retrieve an authoritative job snapshot

#### Scenario: Unsupported protocol version

- **WHEN** a client requests a protocol version not supported by the daemon
- **THEN** the daemon reports incompatibility rather than guessing request semantics

### Requirement: Truthful phase progress

Progress SHALL separate scanning, source hashing, copying, target verification and finalization, with transferred and verified counts distinct. Unknown byte progress SHALL remain unknown; completion SHALL require durable confirmation.

#### Scenario: Remote hashing without byte updates

- **WHEN** a remote hash operation provides no intermediate count
- **THEN** the daemon emits an indeterminate verification phase, not fabricated progress

#### Scenario: All bytes sent but receipt pending

- **WHEN** transfer bytes reach the total before receipt persistence
- **THEN** the job remains finalizing and is not marked successful

### Requirement: Explicit cancellation and waiting states

The daemon SHALL distinguish requested cancellation, stopped workers, retryable waiting conditions and failed integrity checks. It SHALL not allow eject while source access continues.

#### Scenario: Credentials unavailable

- **WHEN** an automatic import lacks noninteractive SSH authentication
- **THEN** the job reports the reason without blocking the control interface

#### Scenario: Cancellation pending

- **WHEN** a worker cannot yet terminate
- **THEN** clients see cancellation pending and eject remains unavailable

### Requirement: Independent notifications and optional unmount

The daemon SHALL provide desktop notifications without the GNOME extension. Automatic regular unmount SHALL be profile-controlled and disabled by default; notifications SHALL distinguish import coverage and removal outcome.

#### Scenario: No extension installed

- **WHEN** a job completes with automatic unmount disabled
- **THEN** a desktop notification reports the import result without claiming the card is unmounted

#### Scenario: Unmount failure

- **WHEN** verified import succeeds but automatic unmount fails
- **THEN** the notification reports saved media and the unmount failure separately
