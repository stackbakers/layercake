# development-session Specification

## Purpose

Developers can use the same persistent environment from the terminal or editor.

## Requirements

### Requirement: Terminal entry

Both base variants MUST provide a configurable shell, Git, sudo and tmux.

#### Scenario: Reconnect

- **WHEN** a user runs `make` or `make tmux` again after detaching
- **THEN** the existing session opens. `make shell` starts the selected shell directly.

### Requirement: Host integration

The container MUST automatically connect an available SSH agent and local X11 display.

#### Scenario: Use a forwarded SSH agent

- **WHEN** a user opens a session with a valid `SSH_AUTH_SOCK`
- **THEN** `ssh-add -l` lists the forwarded agent's identities.

#### Scenario: Start an X11 application

- **WHEN** a user opens a session with a local X11 display, socket and readable Xauthority cookie
- **THEN** applications in the container can use the host display.

#### Scenario: Start an X11 application over SSH with host networking

- **WHEN** a user runs `make tmux` or `make shell` from an SSH session with a loopback display and matching cookie for a service using Linux host networking
- **THEN** the entry point receives the original DISPLAY value and cookie for direct access to the SSH listener. The container stores the cookie in a private, per-display file on an ephemeral filesystem.

#### Scenario: Open VS Code over SSH

- **WHEN** a user opens the project in VS Code from an SSH session with a loopback display or recreates the container
- **THEN** the configured shell starts. The template forwards the SSH display and cookie only when entering a terminal through Make. The Compose configuration is independent of the SSH display.

### Requirement: Terminal clipboard

tmux MUST send copied text to compatible terminal clients via OSC 52.

#### Scenario: Copy and paste locally or over SSH

- **WHEN** a user opens a tmux session in a terminal that supports OSC 52
- **THEN** copying selected pane text sends it to the local clipboard. The terminal's paste function sends clipboard text to the active pane. This works even without an X11 display.

### Requirement: Headless operation

The environment MUST start without a local X11 socket or SSH agent.

#### Scenario: Host without a display

- **WHEN** the project starts on a host without an available X11 display
- **THEN** the terminal and tmux are usable.

### Requirement: Persistent home

The terminal and VS Code MUST use the same service, user, workspace and project-specific home.

#### Scenario: Replace the container

- **WHEN** the user edits their tmux configuration and recreates the container
- **THEN** they find the edited file and their existing project logins when entering through VS Code.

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
