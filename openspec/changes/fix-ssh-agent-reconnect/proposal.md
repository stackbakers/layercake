# Proposal

## Why

SSH forwarding creates a new host socket after a reconnect. Docker keeps the original socket mounted in the running workspace, so Git authentication fails in the tmux pane that survived the disconnect.

## What Changes

- Give each checkout a stable agent endpoint that follows the most recent reachable agent supplied at workspace entry.
- Allow a workspace started headless to acquire an agent later. Opening another session without an agent preserves the active one.
- Document one manual container recreation when adopting the new mount layout.

## Capabilities

### New Capabilities

### Modified Capabilities

- `development-session` gains SSH agent continuity across terminal and editor entry.

## Impact

Generated workspace preparation, Compose runtime, host relay lifecycle, workspace guide and live acceptance tests change. The relay uses the existing host Python installation. Nested Docker runners can select a shared runtime root with `DEVENV_SSH_AGENT_RUNTIME_DIR`.
