# project-tooling Specification

## Purpose

Projects can assemble tools and personal extensions using standard Docker tooling.

## Requirements

### Requirement: Standalone base environment

A newly generated Debian or Alpine project MUST start from its checkout alone.

#### Scenario: First start

- **WHEN** the project builds without neighboring source repositories and with an empty home
- **THEN** base tools and OpenSpec are available. No AI agent is preselected.

### Requirement: Extensibility

Compose and the Dockerfile MUST support any compatible agents, project runtimes, OS and user packages, and additional Dockerfiles.

#### Scenario: Personal Dockerfile

- **WHEN** the project includes an external dotfile stage with its own dependencies
- **THEN** its tools and initialization are available to the project user. The project chooses its own dotfile mechanism.

### Requirement: Current agents

An explicitly updating rebuild MUST obtain the current stable release of any agent selected without a version.

#### Scenario: New release

- **WHEN** a new stable agent version appears after a successful build
- **THEN** `make rebuild` installs that version despite the existing build layer. Ordinary startup does not trigger a template update of the tools.

### Requirement: OpenSpec integration

OpenSpec MUST generate and update workflows for the supported agents configured in the project.

#### Scenario: Set up agents

- **WHEN** the user runs setup for selected agent IDs
- **THEN** Explore, Propose, Apply, Verify and Archive are available through the designated adapters. An empty selection produces no adapters.

### Requirement: Bundled skills

The template MUST ship provision-vm with its prerequisites and template-update.

#### Scenario: VM preview

- **WHEN** a user invokes provision-vm with `--dry-run` in the generated project
- **THEN** they receive the VM configuration without starting a VM. They can obtain commit, delegate-change and its Telegram configuration separately if needed.
