## Why

In the historical template, development checks ran in a Docker toolchain. The additional live workspace test looks for X11 test programs directly on the runner. The generated environment currently exposes the Docker socket only on request. The user's needs should determine the VM guest. Automated tests need a clearly bounded lifetime.

## What Changes

- Mount the local Docker socket and available KVM device during normal development startup.
- Clarify the requested guest in conversation, select a suitable boot source and verify the requested access. Preserve operator VMs and remove automated test fixtures.
- Run full workspace acceptance with X11 tools in the runner and add automated live VM acceptance.
- **BREAKING** Remove the OpenSpec CLI, tool preselection and OpenSpec Make targets from generated environments. Users can install OpenSpec with their agent. The development repository continues to maintain OpenSpec changes.
- Document how to update a child project. A checkout updates its profile lock and Copier release independently.

## Capabilities

### New Capabilities

- `standard-workspace-vms` describes host access, guest and media selection, installation, reuse and readiness.
- `workspace-acceptance` describes runtime checks and the boundary between development tools and the shipped project.

## Impact

This change affects base images, Compose preparation, the VM skill, the acceptance runner and documentation. Automatic socket access gives processes in the development container control of the local daemon. Starting VMs requires hardware virtualization, network access and free storage on the Linux host.
