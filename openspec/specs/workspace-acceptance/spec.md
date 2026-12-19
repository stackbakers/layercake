# workspace-acceptance Specification

## Purpose

Verify generated workspaces through live X11 and VM acceptance tests while preserving project ownership of agent tooling and checkout-specific template updates.

## Requirements

### Requirement: Automated acceptance without host Xvfb

The development repository MUST provide X11 tools for live workspace acceptance.

#### Scenario: Headless host

- **WHEN** the user runs `make acceptance` on a Linux Docker host without Xvfb
- **THEN** the test starts its own X11 display in the runner and verifies the connection from the generated development container.

#### Scenario: Guest hardware acceptance

- **WHEN** live VM acceptance runs on a suitable KVM host
- **THEN** it starts an isolated test fixture in a freshly generated workspace, checks QEMU and the web console and verifies that the fixture's resources are removed after the test.

### Requirement: Tool ownership and template updates

The base template MUST leave agent tool selection to users and identify the update path for each checkout.

#### Scenario: OpenSpec in a generated project

- **WHEN** a new base environment is generated
- **THEN** it contains no OpenSpec installation, adapter preset or OpenSpec Make target. Updates protect the project's own specifications.

#### Scenario: Updated parent lock

- **WHEN** a child project adopts a newer parent profile using `make update`
- **THEN** its instructions describe its own Copier update for local template files and the subsequent image startup.
