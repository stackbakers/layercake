# Tasks

Implementation prerequisites: `support-ssh-targets`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Profile and mount binding

- [x] 1.1 Implement strict NFS profile fields and mountinfo parsing with escaped names and option checks; verify wrong export/type, soft/softerr and absent mount cases.
- [x] 1.2 Implement two-way initialization probes, shared UUID binding and read-only diagnosis; verify deliberately mismatched NFS/SSH roots cannot initialize.
- [x] 1.3 Implement per-run route challenge, pinned descriptors and identity revalidation; verify no file is created below an unmounted local mountpoint.
- [x] 1.4 Document required mount/SSH mappings and supported mount policy; verify the example profile against the disposable integration export.

## 2. Transfer and blocked-worker handling

- [x] 2.1 Compose NFS writes with SSH synchronization, hashing, publication and receipts; verify client-cache equality cannot override server mismatch.
- [x] 2.2 Isolate NFS I/O in supervised processes with retained source claims; verify cancellation remains pending while a worker still has access.
- [x] 2.3 Implement server-side reconciliation for interrupted attempts and common identity for SSH/NFS aliases; verify neither duplicate-copy counting nor unsafe cleanup occurs.
- [x] 2.4 Document blocked-I/O and recovery behavior; verify reported states match injected worker hangs.

## 3. Real NFS acceptance

- [x] 3.1 Provide a dedicated Linux NFS server/client integration setup and required client tooling; verify a real mount is exercised and explicitly report unavailable privileges.
- [x] 3.2 Test missing/replaced mounts, wrong mappings, server-side corruption, SSH loss and hard-mount outage; verify no affected operation is confirmed.
- [x] 3.3 Run complete import/resume/index/verify/eligible flows through the composite backend; verify shared safety tests pass without reconfiguring production exports.
