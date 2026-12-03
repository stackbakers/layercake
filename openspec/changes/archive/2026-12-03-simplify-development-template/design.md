# Design

## Context

Compose currently references a build service from `.vendor/tools`. The associated npm installer pins versions and allows only selected extras. The starter also reads `.devenv.json`, interactive session options and a component lock. The current template updater explicitly protects these files. A compatible transition therefore requires updater changes.

## Goals / Non-Goals

Everyday project changes should be understandable from Compose and the Dockerfile. The first delivery covers the public template. Regenerating the maintainer environment is separate. Acceptance requires a fresh home independent of the existing home's absolute links.

## Decisions

1. Copier generates two project-owned entry points. Compose extends a shared service definition in the template directory. The project Dockerfile builds on the selected Debian or Alpine base. Shared defaults live together in the template directory. Native additional build contexts support further Dockerfiles or prepared images without a component manifest or import CLI.
2. The small Makefile invokes Compose. A host helper discovers UID/GID, SSH socket and optionally display, X11 socket and cookie for the current user. A container entry point initializes only missing home defaults and can invoke an explicitly mounted user hook. These are the only general runtime helpers. Git ignores local values and `secrets.env`. VS Code references the same service. Desktop integration supports Linux with X11 or XWayland.
3. The dev service remains available for repeated exec calls. The terminal entry point attaches to a named tmux session and refreshes the session environment at attach time. Bash is the default. Install an alternative shell in the Dockerfile and select it in Compose. The supplied tmux configuration integrates both X selections.
4. Projects own installation instructions and package managers. Examples for Codex, Claude, OpenCode and DSH live separately from the generated default project. A normal build uses the cache. A rebuild refreshes the base and reruns the relevant installation stages. Compose lists OpenSpec IDs. Explicit Make targets use the supported OpenSpec CLI for setup, extended workflow coverage and updates.
5. The VM skill receives the Docker CLI, Compose and explicit access to the local Docker daemon. KVM, TUN and NET_ADMIN belong to the VM container. The template adopts the skill and relevant history from agent-skills. Commit, delegation, agent-specific reviewers and Telegram remain external. Preserve existing repositories and their refs.
6. Copier metadata records the source and base release. The update skill finds the latest stable SemVer tag, renders on a separate branch, checks conflicts, runs tests and integrates locally. A project already up to date needs no update commit. Migrate custom files only when a contract change requires it.

## Risks / Trade-offs

- Unpinned agent versions may fail on individual distributions. Record installed versions and verify each example through interactive startup.
- A forwarded Docker socket grants host access. Configure access explicitly for VM use. Check X11 with a matching cookie without assuming global display access.
- Docker caches and Compose profiles can hide missing or outdated build dependencies. Test fresh checkouts and a second rebuild with a changed package source on Compose 5.0.0.

## Migration Plan

Check the transition from the last stable contract on a derived test project with custom packages and mounts. Map old installation instructions and integration extensions to the new project files before removing them from the lock/vendor layout. If a mapping is ambiguous, stop on the update branch. The old version remains usable until integration. The update commit can then be reverted individually if needed. Tag the template release after acceptance.
