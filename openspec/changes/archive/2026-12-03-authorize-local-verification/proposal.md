# Proposal

## Why

The template requires agents to verify their work, yet its approval rules can interrupt routine local verification. A work request should give agents sufficient authority to finish the checks it requires.

## What Changes

- Authorize regular local checks, including ordinary Docker use and related host queries, through the work request itself.
- Authorize the full provision-vm workflow when verification requires a VM, including provisioning and cleanup.
- Retain the existing approval rules for other privileged actions and explicit skill requests.

## Capabilities

### New Capabilities

- `local-verification-authorization` defines which verification actions a work request authorizes.

### Modified Capabilities

## Impact

The change affects agent behavior governed by the generated project's guidelines sourced from `template/AGENTS.md`.
