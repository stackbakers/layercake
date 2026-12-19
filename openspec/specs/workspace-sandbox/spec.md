# workspace-sandbox Specification

## Purpose

Support optional Bubblewrap sandboxing on compatible Linux Docker hosts through scoped AppArmor and seccomp policies, with checks during normal workspace startup, terminal entry and editor use.

## Requirements

### Requirement: Workspace sandbox selection

The generated workspace MUST support automatic detection of the installed AppArmor profile on a suitable Linux amd64 Docker host and explicit local selection.

#### Scenario: Profile loaded on the Docker host

- **WHEN** the named profile is visible in enforce mode and the prerequisites are met
- **THEN** normal startup applies the sandbox policies to `dev`.

#### Scenario: Calling container cannot see host profile status

- **WHEN** the user enables the sandbox locally and Docker supports the policies
- **THEN** normal startup attempts to apply them and reports any runtime check failure.

#### Scenario: Host without an available workspace sandbox

- **WHEN** automatic selection finds no matching host configuration or the user disables the sandbox
- **THEN** the workspace starts with the normal Docker configuration.

### Requirement: Effective, scoped security configuration

Sandbox startup MUST apply the AppArmor and seccomp policies to `dev` and preserve all Docker path masks outside `/proc`.

#### Scenario: Development container with sandbox

- **WHEN** Compose creates the selected development container
- **THEN** `dev` receives the named profile in enforce mode, the seccomp profile and the exceptions limited to `/proc`.
- **AND** other Compose services retain their respective security settings.

#### Scenario: Normal workspace entry

- **WHEN** a user runs `make up`, `make shell`, `make mux` or uses the editor
- **THEN** the starter uses the selected policy and checks AppArmor and Bubblewrap when the sandbox is active.
- **AND** Compose manages containers, mounts, networks and the persistent home volume.

#### Scenario: Compose uses Docker client variables

- **WHEN** a workspace contribution uses Docker client variables for interpolation
- **THEN** Compose uses the original values during sandbox startup.

#### Scenario: VS Code replaces the prepared container

- **WHEN** VS Code recreates the prepared container through its Compose lifecycle or reconnects later
- **THEN** with the sandbox active, the editor hooks run as `dev` and check the container actually used.
- **AND** a failed check identifies the recovery procedure on the Docker host.

#### Scenario: Live sandbox acceptance

- **WHEN** live acceptance runs on a supported host with the profile loaded
- **THEN** Bubblewrap and `codex sandbox -- /bin/true` succeed in the generated development container.
- **AND** acceptance checks that Codex denies the write and verifies the Compose lifecycle.
