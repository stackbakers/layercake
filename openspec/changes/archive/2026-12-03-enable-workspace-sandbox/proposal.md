## Why

The base images include Bubblewrap. Docker defaults on the intended AppArmor host prevent setup of the namespaces and mounts required by the Codex sandbox.

## What Changes

- Ship the tested AppArmor profile and corresponding seccomp profile with the template. Installing the AppArmor profile remains an explicit host action.
- Select and verify the workspace sandbox during ordinary startup of the `dev` service. Exempt Docker path masks specifically under `/proc` for the new procfs mount.
- Support standard startup on other hosts. Document a local mode for startup, configuration and troubleshooting.
- Add live acceptance coverage for Bubblewrap, Codex and the Compose lifecycle.

## Capabilities

### New Capabilities

- `workspace-sandbox` describes sandbox selection, container creation and runtime checks.

## Impact

This change affects generated Compose configuration, runtime preparation, host documentation and the acceptance runner. Sandbox startup requires a loaded host profile. Codex remains a separately installable tool.
