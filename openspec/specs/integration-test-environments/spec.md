# integration-test-environments Specification

## Purpose

Give maintainers reproducible, isolated test environments and explicit acceptance results for core imports, remote targets and supported desktop integration.

## Requirements

### Requirement: Repeatable development setup

The project SHALL provide documented initialization and dependency setup commands that prepare its development environment without overwriting existing user configuration. The default container SHALL remain unprivileged and tests SHALL run as a non-root user.

#### Scenario: Fresh checkout

- **WHEN** a maintainer initializes a checkout with the documented base image available
- **THEN** the documented setup prepares valid Compose configuration and the tools needed for container-level tests

#### Scenario: Repeated initialization

- **WHEN** initialization runs with existing configuration
- **THEN** it preserves that configuration and reports invalid required values instead of replacing them

### Requirement: Explicit acceptance prerequisites

Each requested acceptance suite SHALL check its environment and feature prerequisites, return a nonzero result when any required prerequisite or test is unavailable, and reject an empty selection or skipped required cases. General development runs SHALL identify optional skips without presenting them as acceptance.

#### Scenario: SSH server unavailable

- **WHEN** SSH acceptance is requested without a runnable test server
- **THEN** the command fails with the missing prerequisite and a setup action instead of succeeding through fixture skips

#### Scenario: Desktop feature not implemented

- **WHEN** acceptance is requested for an absent service or extension implementation
- **THEN** the result identifies the missing feature and does not count an environment readiness check as functional acceptance

### Requirement: Optional developer-container orchestration

The project SHALL support explicitly selected orchestration from the developer container using a supplied Docker daemon and KVM access for the suites that need them. Default startup SHALL require neither access. Both controller modes SHALL use the same acceptance scenarios and evidence criteria; an unavailable selected mode SHALL fail without silently switching modes.

#### Scenario: Container controller selected

- **WHEN** the operator enables the optional configuration with the capabilities required by the selected suite
- **THEN** the suite can provision and control its owned test containers or VMs from the developer container and records the controller mode

#### Scenario: Access not supplied

- **WHEN** ordinary development starts without Docker daemon or KVM access
- **THEN** core development remains available and container orchestration is not automatically enabled

### Requirement: Verified controller capabilities and endpoints

Controller readiness SHALL verify required daemon access, endpoint reachability, storage mappings and usable KVM acceleration under the configured user. A CLI binary or device node alone SHALL NOT establish readiness. Missing capabilities SHALL name the operator action and prevent dependent acceptance without an implicit emulation fallback.

#### Scenario: Docker CLI without daemon access

- **WHEN** the CLI is installed but the configured daemon cannot be reached or authorized
- **THEN** Docker-dependent acceptance fails with the connection or permission prerequisite

#### Scenario: KVM device exists but is unusable

- **WHEN** KVM access or VM creation fails for the configured user
- **THEN** VM acceptance reports the failure and does not silently use software emulation

#### Scenario: Controller and daemon use different paths

- **WHEN** a bind source is visible in the controller but cannot be verified on the daemon host
- **THEN** provisioning rejects the mapping before writing test data

### Requirement: Persistent and owned container-controlled guests

Container-controlled VMs SHALL retain their disks, ownership records and results outside the container writable layer, prevent concurrent writers to a disk, and reconcile ownership after controller restart. Interruption tests SHALL stop only the selected guest and verify its exit before restarting its persistent disks. Uncertain ownership SHALL prevent destructive cleanup.

#### Scenario: Controller recreated

- **WHEN** the developer container is recreated with existing VM storage
- **THEN** it preserves disks and evidence and checks ownership before starting or cleaning up a guest

#### Scenario: Guest interruption selected

- **WHEN** abrupt-restart acceptance interrupts one guest
- **THEN** the controller remains available, records the guest exit and restarts the same test disks without replacing the scenario with a controller restart

#### Scenario: Desktop guest without USB passthrough

- **WHEN** Docker and KVM are available but a physical reader is not passed through
- **THEN** desktop readiness and physical-media acceptance remain separately reported and the physical scenarios cannot pass

### Requirement: Isolated helper-free SSH acceptance

The project SHALL provide an isolated real SSH test target without mdma, Python or rsync, using generated test credentials and trusted host keys. Acceptance SHALL exercise bash and zsh as server-side account shells, authentication failures and real connection loss, including a writer whose exit remains unproven.

#### Scenario: Helper-free import

- **WHEN** the remote suite runs against its minimal test server
- **THEN** it exercises import and audit operations through real SSH and verifies that the prohibited helper tools are unavailable on that server

#### Scenario: Connection interrupted during a write

- **WHEN** the test controller cuts a live SSH connection before server-side writer exit is established
- **THEN** acceptance checks retained ambiguous staging, withheld confirmation and independently observed recovery after connectivity returns

### Requirement: Real NFS acceptance environment

The project SHALL provide a disposable Linux test environment with a genuine hard-mounted NFS export and authenticated SSH access to the same archive. NFS acceptance SHALL verify actual mount identity and exercise missing or replaced mounts, incorrect route mapping, server corruption, SSH loss and hard-mount server outage.

#### Scenario: Synthetic mount supplied

- **WHEN** tests use injected mount records or a local transport stub
- **THEN** the report identifies them as synthetic regression tests and does not count them as real NFS acceptance

#### Scenario: Hard-mount outage

- **WHEN** the NFS server becomes unreachable while a worker accesses the hard mount
- **THEN** acceptance observes responsive control and retained source ownership until worker exit, and cannot pass by assuming a requested stop succeeded

### Requirement: Abrupt-restart storage acceptance

The project SHALL provide an operator-controlled disposable VM procedure that abruptly stops a running import without guest shutdown and checks recovery after restart on persistent test storage. The report SHALL record the storage stack and interruption boundary and distinguish VM interruption from physical-device power-loss proof.

#### Scenario: Import interrupted after publication

- **WHEN** the VM is abruptly stopped after publication and restarted with its test disks intact
- **THEN** the procedure checks source preservation, existing-file preservation, receipt and journal recovery, and fresh verification before confirmation

### Requirement: Synchronized persistence boundaries

The project SHALL synchronize each abrupt-restart interruption at the selected persistence operation - publication, target receipt or local commit - and validate the durable artifacts of that operation, so that a publication interrupt requires the absence of any target receipt and of any local commit. The procedure SHALL reject an observation whose durable state belongs to a different persistence step instead of counting it as a boundary interrupt.

#### Scenario: Interrupt at the receipt boundary

- **WHEN** the target receipt is the selected boundary and the import is stopped after the receipt is persisted but before the local commit
- **THEN** exactly that state is accepted, a persisted receipt without a local commit is never reported as a publication interrupt, and recovery reconciles the receipt with the local journal

#### Scenario: Selected operation does not match the durable state

- **WHEN** the announced operation is not the selected boundary, or the durable artifacts belong to a different persistence step
- **THEN** the observation is rejected as unconfirmed instead of being counted as a boundary interrupt

### Requirement: Supported desktop acceptance

The project SHALL provide a readiness check and acceptance procedure for Ubuntu 26.04.1 with GNOME Shell 50 and Wayland, real UDisks/Polkit and a graphical user session. Static checks and private bus simulations SHALL remain distinct from actual device, user-service and extension acceptance.

#### Scenario: Container has GJS only

- **WHEN** static or simulated desktop tests run without the supported graphical session
- **THEN** they cannot establish supported GNOME, device-mount or user-service acceptance

#### Scenario: Physical device scenarios requested

- **WHEN** card replacement, multi-partition or multi-slot acceptance is requested without the corresponding disposable media and reader
- **THEN** those scenarios remain unavailable with an explicit operator action and prevent a complete suite pass

### Requirement: Owned privileged provisioning and cleanup

Privileged setup SHALL be explicitly selected and limited to a designated disposable test environment and identified test resources. Cleanup SHALL preserve unrelated configuration and media, retain resources when regular unmount or worker termination is unproven, and report incomplete cleanup. Ordinary container startup SHALL not attach host device-management buses or enable desktop automation.

#### Scenario: Fixture setup partially fails

- **WHEN** provisioning fails after creating a test export or mount
- **THEN** cleanup handles only recorded owned resources and preserves unrelated export configuration

#### Scenario: Test mount remains busy

- **WHEN** regular unmount fails or a worker may still access test storage
- **THEN** cleanup reports the retained resources and does not remove their backing directories or claim successful removal

### Requirement: Traceable acceptance evidence

Each acceptance run SHALL produce a report identifying the tested revision, suite and scenarios, environment and tool versions, actual transport/filesystem, results and unavailable conditions. Reports SHALL distinguish failures from missing prerequisites, exclude secrets, and count only completed scenarios as passed; existing task checkboxes SHALL not substitute for evidence.

#### Scenario: Environment ready but cases not run

- **WHEN** provisioning and prerequisite checks succeed without executing feature scenarios
- **THEN** the report records readiness only and grants no feature acceptance

#### Scenario: Credential-bearing environment

- **WHEN** a run uses SSH identities or an agent
- **THEN** the report omits private keys, agent contents and secret environment values

### Requirement: Actionable operator instructions

The project SHALL document which setup steps run on the development host, inside the container and in each VM or desktop session. It SHALL state required operator actions for virtualization, disposable storage, device passthrough and optional private-camera fixtures, without requiring access to a production archive.

#### Scenario: Maintainer has only the development container

- **WHEN** the maintainer requests the external acceptance setup instructions
- **THEN** the instructions identify the host/VM and hardware steps they must perform and the container-level tests already available
