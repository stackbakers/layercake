# Proposal

## Why

Remote archives must receive the same safety guarantees as local imports without requiring an installed mdma helper. OpenSSH and checked Linux utilities can provide the required transfer, synchronization and verification operations.

## What Changes

- Implement the shared target contract over OpenSSH and ordinary Linux shell utilities.
- Perform remote full-file hashing, file/directory synchronization, no-replace publication and receipt storage.
- Honor SSH host aliases and agents, enforce host-key validation and support noninteractive operation.
- Handle missing acknowledgements by reconciling remote state; never interpret a disconnected command as confirmed success.

## Capabilities

### New Capabilities

- `ssh-targets`: Helper-free SSH target operations with the verified-imports safety contract.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

SSH transport, fixed remote command protocol, target capability checks and a real OpenSSH test fixture. Remote mdma, Python and rsync are not required. No NFS backend, custom server daemon or weakened verification fallback.

Implementation prerequisites: `audit-imported-media`. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
