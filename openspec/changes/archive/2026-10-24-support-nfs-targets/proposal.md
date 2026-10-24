# Proposal

## Why

A mounted path can hide a missing NFS mount or serve client-cached bytes during verification. NFS imports need explicit mount identity and server-side verification over the independently authenticated SSH path.

## What Changes

- Add an explicit NFS profile with mount path, expected export, SSH alias and server path.
- Prove the NFS/SSH mapping during target initialization and check mount/target identity for each run.
- Write staging through NFS, then synchronize, verify and publish on the server through SSH.
- Reject soft/softerr mounts and isolate potentially blocking NFS I/O in worker processes.
- Withhold eligibility whenever SSH verification or mount identity is unavailable.

## Capabilities

### New Capabilities

- `nfs-targets`: NFS data transfer bound to a verified server path and server-side commit protocol.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

NFS mount inspection, NFS/SSH composite backend, isolated workers and real Linux NFS integration tests. No NFS server reconfiguration, automatic mount administration or client-only verification fallback.

Implementation prerequisites: `support-ssh-targets`. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
