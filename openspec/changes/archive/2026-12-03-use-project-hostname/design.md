# Design

## Context

The base template reads the validated ASCII project name from Copier answers. Its runtime derives a separate Compose project identifier with a checkout hash or a team suffix. Terminal sessions and VS Code use the generated Compose model.

## Goals / Non-Goals

Provide a recognizable hostname across entry points while preserving checkout-specific Compose resource isolation. Personal tmux configuration and downstream project updates are outside this change.

## Decisions

Pass the original project name into the shared Compose defaults alongside the scoped Compose identifier. Apply the hostname before profile and project contributions so Compose can override it or clear it with `hostname: !reset null`. Restrict the default hostname to the first 64 characters to fit the Linux hostname limit. Omit it when the effective workspace configuration sets `uts: host` or shares a service or container network namespace, including when a Compose file appended by `project.mk` sets the namespace. A host network alone still allows a private hostname. Standalone preparation can generate the workspace model before the appended files exist.

A tmux-only change would depend on the user's status format. Setting the hostname also serves shell prompts and the existing tmux host expansion.

## Risks / Trade-offs

Projects with a common 64-character prefix can display the same hostname. Compose continues to distinguish resources by its scoped project identifier.

## Migration Plan

Generated projects receive the default through their normal template update. Run `make up` on the host when ready to recreate the dev container and start a fresh tmux session.
