# Design

## Context

Requires implemented support-ssh-targets and its shared import/audit prerequisites. Both SSH and an NFS mount address the user's destination server. A pathname existing locally is insufficient to prove that an expected export is mounted.

## Goals / Non-Goals

**Goals:** Use NFS for data movement while preserving server-side verification and all core recovery guarantees.

**Non-Goals:** Mount administration, NFS server reconfiguration, a client-cache-only success mode or a separate receipt format.

## Decisions

### Composite backend and mapping

An nfs target profile supplies mount_path, expected_export, relative_root, ssh_host and server_root. Parse /proc/self/mountinfo with its escape conventions and mount IDs; verify nfs/nfs4 type, expected export and absence of soft/softerr flags. Reject unsupported mounts before staging.

init-target performs a two-path challenge: create a random nonce in a private initialization staging area through the pinned NFS mount, fsync/close it, and read/hash it through SSH. Prove the reverse path through an SSH-created nonce visible on NFS before accepting the persistent target UUID. Only owned probes are cleaned up. This detects incorrect path mapping without assuming an NFS export string equals a server-local filesystem path.

On each run check the stored target UUID through both routes and repeat a fresh staging challenge before any media transfer. This run-time challenge is part of mutating import preflight, not read-only doctor/dry-run. Reject changed mappings rather than automatically initializing another target.

### Mount-safe data path

Pin directory descriptors inside the validated mount and perform relative no-follow opens. Revalidate the pinned mount identity and /proc/self/mountinfo before each operation/confirmation; never reopen a missing mountpoint as a local path. Do not traverse symlinks or nested mounts to escape the bound archive. A mount change stops confirmation and requires recovery even if a pinned old mount remains accessible.

Write a fresh staging attempt through NFS, complete client fsync and close, then hand its relative path to the SSH backend for server fsync, complete hashing, final no-replace publication, directory persistence and receipt publication. Media writes and their source hashes use the core engine. Server-side full verification is authoritative; matching reads from the NFS client do not replace it.

Use the same target UUID for NFS and SSH aliases. Require server-local filesystem persistence operations to succeed even if NFS has acknowledged a write earlier. Document that NFS server/export configuration and storage must honor their reported guarantees; mdma does not inspect privileged export configuration or alter it. No verification-only route based on stale cache is available when SSH is down.

### Worker isolation

Execute blocking NFS operations in supervised processes, with source claims held by workers as well as their supervisor. Pipe versioned progress to the controller. A requested termination is not a confirmed termination: if a worker is stuck in kernel I/O, keep cancellation_pending, retain source ownership and refuse eject until exit/handle closure is established. No force-unmount or kill-success fiction.

Recovery uses the SSH backend to inspect ambiguous destination attempts. Do not reuse or remove staging potentially still written by an NFS worker. New attempts use unique paths only after source ownership allows restarting.

### Verification environment

Add NFS client tooling to a dedicated integration environment, not to the ordinary SSH server requirements. Run real NFS integration on Linux hosts/VMs with controlled exports and privileges; do not assume an unprivileged development container can mount NFS. Test wrong mappings, missing/replaced mounts, rejected soft mounts, server outage, hung-worker cancellation, same-size server corruption and alias identity. Mocks cover parsing and control flow but cannot stand in for NFS acceptance.

## Risks / Trade-offs

- Hard mounts can block indefinitely -> isolate workers and retain truthful pending state.
- Two access paths can be configured incorrectly -> fresh two-path challenge, identity binding and descriptor-relative writes.
- Server storage may lie about persistence -> document the same trusted-storage boundary as verified-imports.
- Extra probes and remote hashes cost I/O -> keep them mandatory for confirmation.

## Migration Plan

Introduce explicit nfs profiles; do not silently treat an NFS mount as an ordinary local backend. The local backend must reject detected NFS destinations and direct users to an nfs profile. Preserve existing target UUIDs when initialized on the same archive, verify route mapping and retain all existing receipts. Rollback disables NFS imports without changing server exports or deleting destination files.
