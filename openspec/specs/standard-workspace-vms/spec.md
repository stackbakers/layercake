# standard-workspace-vms Specification

## Purpose

Enable VM provisioning from a standard development workspace with local Docker and KVM access, guest selection and access verification, and separate lifecycles for operator VMs and temporary test guests.

## Requirements

### Requirement: Standard environment for Docker and KVM

Normal development startup MUST expose the available local Docker socket and KVM with the appropriate groups.

#### Scenario: Enter the standard shell

- **WHEN** a user opens their normal development environment on a supported Linux host
- **THEN** the development user can access the host daemon and KVM device through the ordinary entry point.

### Requirement: Generic dialogue and boot source

The skill MUST complete a guest request without prescribing a distribution or media type and provision the guest in the QEMU container.

#### Scenario: Invocation without arguments

- **WHEN** the user invokes `$provision-vm` without other context
- **THEN** the skill first asks for the operating system. After an open-ended answer such as “Ubuntu”, it suggests a suitable version and clarifies the edition if the intended use leaves it open.

#### Scenario: Complete guest request

- **WHEN** the request specifies the operating system, version and intended use
- **THEN** the skill uses those details, selects a suitable QEMU identifier or boot medium and proposes the required resources. It configures the guest for the selected medium and verifies the requested access before reporting readiness.

### Requirement: Lifetime and cleanup

Provisioning MUST preserve operator VMs and remove an automatically generated test fixture after its test.

#### Scenario: Test success, failure or interruption

- **WHEN** the test process ends, is interrupted or container creation partially fails
- **THEN** cleanup removes only its own temporary Compose project, including the container, network and volume. A test failure remains visible as an error. Successful cleanup removes local run files.

#### Scenario: Concurrent operator and test VMs

- **WHEN** an automated test uses the same operating system or requested name as an operator VM
- **THEN** it gets a separate project name, disk and, by default, a dynamic host port. The operator VM retains its configuration and data.

#### Scenario: Daemon unreachable during cleanup

- **WHEN** the test run cannot remove its Docker resources
- **THEN** it reports an error and retains the configuration for the run-specific cleanup command.
