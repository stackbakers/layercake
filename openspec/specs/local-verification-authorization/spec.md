# local-verification-authorization Specification

## Purpose

Define which local verification actions agents can perform under the authority of the current work request.

## Requirements

### Requirement: Regular local verification

The agent SHALL treat the work request as approval for the regular local checks needed to verify that work, including ordinary Docker operations and associated Docker host queries.

#### Scenario: Verification needs a local container

- **WHEN** a required check uses an ordinary local container and needs to query the Docker host
- **THEN** the agent performs both operations without seeking separate approval

### Requirement: VM-based verification

When local verification requires a VM, the agent SHALL be authorized to invoke the full provision-vm workflow, including required privileged operations, Docker host checks and cleanup.

#### Scenario: The work request does not name a skill

- **WHEN** verification of the requested work requires a VM and the user has not named provision-vm
- **THEN** the agent may select the skill and complete its workflow without a separate approval prompt

### Requirement: Other privileged operations

The agent SHALL obtain explicit approval for other privileged operations unless an existing authorization covers them.

#### Scenario: A privileged container falls outside the VM workflow

- **WHEN** a check requires additional container capabilities outside the authorized skill workflow and no existing approval covers them
- **THEN** the agent presents the exact commands, purpose and effects and waits for explicit approval
