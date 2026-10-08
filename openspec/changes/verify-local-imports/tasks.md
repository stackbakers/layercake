# Tasks

Implementation prerequisites: `plan-media-import`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Backend and target identity

- [x] 1.1 Implement the target contract and local capability checks including rejection of network-mounted destinations; verify contract tests and unsupported persistence/hardlink behavior.
- [x] 1.2 Implement init-target identity creation and owned write probes plus read-only doctor; verify repeat initialization preserves UUID and doctor changes no files.
- [x] 1.3 Implement bounded source claims shared by future workers; verify concurrent CLI processes cannot claim the same canonical source.
- [x] 1.4 Document target requirements and the trusted-storage boundary; verify documentation matches preflight failure messages.

## 2. Copy and publication

- [x] 2.1 Implement source snapshots, full initial hashing and copy-stream rehashing; verify source mutation, short reads and memory-bound large-file tests.
- [x] 2.2 Implement exclusive attempt staging and file/ancestor-directory synchronization; verify full-disk, short-write and every fsync failure prevents confirmation.
- [x] 2.3 Implement no-replace hardlink publication and complete staged/final hashing; verify competing publishers, same-size/mtime corruption and collision preservation.
- [x] 2.4 Implement fresh duplicate candidate checks with the same persistence requirements; verify stale index/stat information cannot skip verification.
- [x] 2.5 Add protocol documentation covering copy versus verification phases and observable partial publication; verify examples against integration results.

## 3. Journal, receipts and recovery

- [x] 3.1 Implement versioned SQLite tables/migrations with foreign keys and FULL synchronization on local storage; verify rollback, unknown-schema rejection and journal restart behavior.
- [x] 3.2 Implement immutable group receipts and target-first/local-second confirmation; verify sidecar failure and receipt-write/readback failure leave groups unconfirmed.
- [x] 3.3 Implement resume using saved plans and fresh reconciliation; verify crashes after publication, target receipt and before/after SQLite commit without unchecked duplicates.
- [x] 3.4 Implement full restart of partial transfers and ownership-limited cleanup; verify active/unknown staging and symlinks are never removed.
- [x] 3.5 Document state transitions and recovery commands; verify examples against crash-recovery fixtures.

## 4. Commands and end-to-end safety

- [x] 4.1 Expose real import, status and resume with shared JSON/exit codes and progress events; verify status is historical and final inventory changes keep a job incomplete.
- [x] 4.2 Implement independent-group continuation, cancellation and classified retries; verify integrity failures remain visible and cancellation waits for worker exit.
- [x] 4.3 Run the shared local backend suite and subprocess-kill tests at every persistence boundary; verify no source mutations, overwrite or false confirmation occurs.
- [ ] 4.4 Execute a VM abrupt-restart acceptance test on a disposable filesystem; record storage/environment details and do not equate process-kill tests with power-loss acceptance.
