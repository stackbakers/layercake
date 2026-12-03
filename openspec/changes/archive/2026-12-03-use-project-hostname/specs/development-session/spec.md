# Spec Delta

## Purpose

Developers can use the same persistent environment from the terminal or editor.

## ADDED Requirements

### Requirement: Project hostname

The development container SHALL default to the first 64 ASCII characters of the Copier project name and SHALL honor an explicit Compose hostname for the development service. The template SHALL omit the default when the effective Compose configuration sets a host UTS namespace or shares the network namespace of a service or container. A Compose hostname reset SHALL restore Docker's default hostname behavior.

#### Scenario: Identify a project in tmux

- **WHEN** a developer starts a fresh container for `maintenance` with the default hostname
- **THEN** the shell command `hostname` returns `maintenance` and tmux expands `#h` to `maintenance`.

#### Scenario: Long project name

- **WHEN** the project name exceeds 64 characters and the container uses the default hostname
- **THEN** the hostname contains exactly the first 64 characters of the project name.

#### Scenario: Explicit service hostname

- **WHEN** the effective project or profile configuration specifies `hostname: buildbox` for the development service
- **THEN** the running container reports `buildbox` as its hostname.

#### Scenario: Shared container namespaces

- **WHEN** the effective configuration, including Compose files appended by `project.mk`, sets `uts: host`, `network_mode: service:<service>`, or `network_mode: container:<container>`
- **THEN** the template supplies no hostname default.

#### Scenario: Reset the hostname

- **WHEN** the effective project or profile configuration clears the development service hostname with `hostname: !reset null`
- **THEN** Compose lets Docker supply the container hostname.
