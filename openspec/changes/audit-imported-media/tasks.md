# Tasks

Implementation prerequisites: `verify-local-imports`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Indexing existing archives

- [ ] 1.1 Confirm the prerequisite backend supports listing/hash/receipt reads and implement the target-scoped content index migration; verify old local state migrates transactionally.
- [ ] 1.2 Implement index-target with internal-namespace exclusion and streaming full hashes; verify legacy filenames/media remain byte-for-byte and path-for-path unchanged.
- [ ] 1.3 Connect index candidates to import duplicate lookup without bypassing fresh checks; verify stale same-size/mtime candidates are rejected.
- [ ] 1.4 Document indexing and adoption of old archives; verify a fixture archive is indexed and then adopted through normal import receipts.

## 2. Fresh audits and eligibility

- [ ] 2.1 Implement verify JOB with current target identity/hash checks and audit observations; verify missing, unreadable, replaced and corrupted target cases.
- [ ] 2.2 Implement eligible with fresh source/target hashes, current target persistence checks, source claims and complete current group coverage; verify changed source paths, replaced targets with failed synchronization, missing sidecars and unknown files do not receive misleading eligibility.
- [ ] 2.3 Implement human/JSON historical-versus-current reporting; verify checked_at, reasons and per-file versus whole-card coverage assertions.
- [ ] 2.4 Document that eligibility is time-bound and never deletes files; verify documented commands do not change source/media content.

## 3. Receipt recovery and integration

- [ ] 3.1 Implement explicit verify --recover-state and automatic missing-mapping recovery for eligible; verify a deleted local test database can recover mappings only after receipt validation.
- [ ] 3.2 Reject unsupported/malformed receipts, unsafe paths and foreign target identities; verify no recorded configuration is executed or used to redirect the target.
- [ ] 3.3 Run integration scenarios from legacy indexing through import, corruption, verification and state recovery; verify an index or old receipt alone never authorizes eligibility.
