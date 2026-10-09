# Proposal

## Why

The development container cannot reproduce the SSH, NFS, abrupt-restart and Ubuntu desktop acceptance conditions required by the existing changes. Optional fixture skips and checked task boxes can conceal missing acceptance evidence, so maintainers need explicit, reproducible test environments and commands that reject unavailable required conditions.

## What Changes

- Make the unprivileged development container self-sufficient for core, real localhost SSH, private D-Bus and GJS/static checks, with declared system packages and reproducible Python environment setup.
- Implement the currently empty `make init` contract and preserve existing configuration while preparing Compose and development dependencies.
- Add an optional minimal SSH test service without mdma, Python or rsync, covering real server-side bash/zsh shells, authentication failures and controlled connection interruption.
- Provide disposable Linux VM provisioning and runners for genuine NFS/SSH integration and abrupt-restart acceptance on persistent test storage.
- Prepare an Ubuntu 26.04.1 GNOME 50 Wayland acceptance environment and operator instructions for UDisks, user-service and extension testing as those features become available.
- Add explicit prerequisite checks and evidence reports that distinguish unavailable environments, missing feature implementations, optional skips and completed acceptance.
- Restrict privileged provisioning and cleanup to designated test resources; keep the ordinary development container unprivileged.

## Capabilities

### New Capabilities

- `integration-test-environments`: Developer-facing environment initialization, isolated integration provisioning, mandatory-suite execution and traceable acceptance evidence.

### Modified Capabilities

None. Import, target, device, service and extension safety contracts remain owned by their existing changes/specifications; this change supplies the environments and execution contract needed to test them.

## Impact

`infra/`, `docker-compose.yml`, `.devcontainer/devcontainer.json`, `Makefile`, `.env.example`, development environment scripts, test runners/fixtures and test-environment documentation. Reuse the Python dev dependencies in `pyproject.toml`; add development-only OpenSSH, GNU utility, D-Bus, Gio and GJS tooling. External VM provisioning requires a user-provided virtualization host and disposable disks; physical device acceptance requires disposable media and a reader.

No production server setup, host bus/socket passthrough, privileged default container, automatic service/extension activation or implementation of pending desktop features. Infrastructure setup can proceed independently; each feature acceptance suite additionally requires its actual implementation. Existing acceptance task states are not changed by this proposal.
