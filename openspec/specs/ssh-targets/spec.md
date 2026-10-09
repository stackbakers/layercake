# ssh-targets Specification

## Purpose

Provide authenticated, helper-free remote archive access while preserving the same integrity, persistence and recovery guarantees as local imports.

## Requirements

### Requirement: Helper-free target support

The system SHALL support SSH targets using a regular Linux shell account and capability-checked standard utilities without installing mdma, Python, rsync or a resident helper remotely. Unsupported mandatory operations SHALL fail before media transfer.

#### Scenario: Server without mdma or Python

- **WHEN** the server provides the required shell utilities but no mdma or Python
- **THEN** initialization and verified import succeed

#### Scenario: Missing synchronization capability

- **WHEN** the server cannot perform the required file or directory synchronization
- **THEN** the target is rejected without downgrading verification

### Requirement: Authenticated remote identity

The system SHALL use configured OpenSSH aliases and enforce host-key validation. Background operation SHALL use noninteractive authentication and fail visibly when credentials or trusted host keys are unavailable.

#### Scenario: Changed host key

- **WHEN** the remote server presents a different host key
- **THEN** the operation fails before source content is transmitted

#### Scenario: Unavailable agent key

- **WHEN** an automatic job cannot authenticate without prompting
- **THEN** it reports the authentication problem and does not hang awaiting input

### Requirement: Shared verified import behavior

SSH imports and audits SHALL satisfy verified-imports and archive-audit contracts, including complete hashes, fresh duplicate checks, non-overwrite publication, durable receipts and source preservation.

#### Scenario: Existing different remote file

- **WHEN** a destination already contains different bytes under the planned name
- **THEN** it is preserved and the collision is handled without overwrite

#### Scenario: Successful transfer but failed receipt

- **WHEN** remote media write succeeds but receipt persistence fails
- **THEN** the source is not confirmed

### Requirement: Server-side independent verification

The system SHALL close and synchronize remote writes and independently read complete remote content for hashing, including the published final path. A local send-stream digest or SSH exit status alone SHALL NOT constitute target verification.

#### Scenario: Remote corruption

- **WHEN** remote staged bytes differ from the transmitted source bytes
- **THEN** server-side verification fails and no success receipt is issued

### Requirement: Remote arguments remain data

The system SHALL transport supported path values losslessly and prevent filenames, metadata and configuration values from becoming executable shell expressions. Malformed protocol output SHALL be an error.

#### Scenario: Shell metacharacters in paths

- **WHEN** a supported path includes quotes, newlines, dollar signs or command-substitution text
- **THEN** the intended file is processed without executing that text

#### Scenario: Unexpected output

- **WHEN** remote startup scripts add unrecognized text to a protocol response
- **THEN** the operation is not interpreted as confirmed success

### Requirement: Ambiguous operation recovery

After loss of a remote acknowledgement the system SHALL reconcile current target identity, content and receipts before retrying or confirming the operation. It SHALL preserve data whose ownership cannot be established.

#### Scenario: Disconnect after publication

- **WHEN** the SSH connection drops after publication but before acknowledgement
- **THEN** resume checks the final file and receipt rather than blindly replacing or duplicating it

#### Scenario: Remote operation still running

- **WHEN** the old remote writer has not been shown to finish
- **THEN** its staging file is not concurrently reused or deleted
