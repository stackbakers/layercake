# Spec Delta

## ADDED Requirements

### Requirement: SSH agent continuity

Each checkout SHALL expose the most recently accepted reachable SSH agent through a stable endpoint shared by its running development sessions. Terminal entry, workspace startup and editor initialization SHALL accept a newly supplied agent.

#### Scenario: Reconnect after losing the original SSH transport

- **WHEN** a user reconnects with a different forwarded socket and invokes `make mux`
- **THEN** the original pane in the same running container can list identities and sign with the newly supplied agent using its existing environment.

#### Scenario: Acquire an agent after headless startup

- **WHEN** a user starts a workspace without an agent and later opens a shell with a reachable agent
- **THEN** the workspace is usable from startup and the original shell can subsequently access that agent.

#### Scenario: Share a checkout between attachments

- **WHEN** another session opens without a reachable agent
- **THEN** existing and new panes retain access to the previously selected agent while it remains reachable.

#### Scenario: Concurrent use and checkout isolation

- **WHEN** two entries supply reachable agents for one checkout
- **THEN** the last serialized update selects the agent for new connections, established connections keep their original upstream until closure, and other checkouts keep their own selection.
