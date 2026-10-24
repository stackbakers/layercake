# nfs-targets Specification

## Purpose

Support mounted NFS destinations without mistaking client caches, missing mounts or ambiguous write completion for a verified server-side copy.

## Requirements

### Requirement: Explicit NFS and SSH path binding

An NFS target SHALL specify its mount path, expected NFS export, SSH host and server-side root. Initialization SHALL prove both paths address the same target through a fresh random probe and a shared persistent target identity.

#### Scenario: Incorrect server path

- **WHEN** NFS and SSH paths point to different directories
- **THEN** initialization fails and cannot establish a usable target

### Requirement: No mountpoint fallback

The system SHALL validate NFS filesystem type, mount identity, export and target identity before and during a run. It SHALL not write through the underlying local directory when the expected mount is absent or replaced.

#### Scenario: Unmounted destination

- **WHEN** the configured mountpoint exists as a local directory but NFS is not mounted
- **THEN** the job fails without writing media or metadata there

#### Scenario: Mount replaced mid-run

- **WHEN** the observed mount identity changes during a transfer
- **THEN** the job stops confirming affected operations and requires reconciliation

### Requirement: Server-confirmed persistence and integrity

The system SHALL write and close NFS staging, complete client synchronization, then perform server-side synchronization, full-content checks and no-replace publication through SSH. It SHALL satisfy the verified-imports and archive-audit contracts.

#### Scenario: Client cache disagrees with server

- **WHEN** a client read matches the source but server bytes do not
- **THEN** the server-side comparison fails and the source remains unconfirmed

#### Scenario: SSH verifier unavailable

- **WHEN** NFS remains writable but SSH is unavailable
- **THEN** the job cannot publish a confirmed result or grant eligibility

### Requirement: Safe supported mount policy

The system SHALL reject soft and softerr NFS mounts and report the unsupported mount option without changing mount or server configuration.

#### Scenario: Soft mount

- **WHEN** the configured NFS mount uses soft or softerr
- **THEN** preflight fails before transferring media

### Requirement: Responsive control during blocked I/O

The system SHALL isolate NFS I/O from the control interface. A cancellation request or worker timeout SHALL NOT imply that a kernel-blocked worker has stopped, that its source handles are closed or that the medium is removable.

#### Scenario: Server outage on hard mount

- **WHEN** an NFS operation blocks while the user requests cancellation
- **THEN** the interface remains responsive and reports cancellation pending until worker termination is confirmed

### Requirement: Alias identity and safe recovery

The system SHALL identify an archive reached through NFS and SSH as the same target when their persisted target identities match. Recovery SHALL inspect server state before retrying ambiguous writes or publication.

#### Scenario: Same archive through two routes

- **WHEN** one archive is accessed through its NFS profile and its SSH profile
- **THEN** the routes do not count as independent target copies

#### Scenario: NFS interruption after writing

- **WHEN** a worker exits before its server-side verification completes
- **THEN** resume reconciles the staged bytes on the server and does not assume success
