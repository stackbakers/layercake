# Tasks

Implementation prerequisites: `audit-imported-media`, `manage-removable-media`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. User-session scheduling

- [ ] 1.1 Implement mdma daemon, single bus-name ownership and opt-in user unit; verify a second daemon is rejected and installation does not enable automation.
- [ ] 1.2 Implement explicit source-profile matching, startup enumeration and event debounce; verify unknown devices, ambiguous matches and event bursts do not create unwanted jobs.
- [ ] 1.3 Implement insertion tracking, job queueing and core source claims; verify unchanged completed media do not loop and independent cards follow configured concurrency.
- [ ] 1.4 Document profile opt-in, session/agent prerequisites and service installation; verify commands in an Ubuntu user session.

## 2. Worker control and D-Bus API

- [ ] 2.1 Implement supervised core workers and restart reconciliation; verify surviving workers retain claims and recovered incomplete jobs require explicit Resume.
- [ ] 2.2 Implement all version-1 methods, snapshots, signals and named errors from design.md; verify contract tests for invalid versions, devices, jobs and state transitions.
- [ ] 2.3 Implement persisted event sequences and throttled phase/counter forwarding; verify snapshot recovery after missed signals and indeterminate remote hash progress.
- [ ] 2.4 Implement cancellation pending and backend waiting/error states; verify the control interface remains responsive without falsely releasing ownership.
- [ ] 2.5 Document the D-Bus interface and progress schema; verify a standalone client can list, start, cancel and resume fixture jobs.

## 3. Notifications and optional unmount

- [ ] 3.1 Implement daemon-owned desktop notifications independent of the extension; verify absent notification services do not affect integrity or completion.
- [ ] 3.2 Implement default-disabled auto_unmount only after confirmed selected-media completion and stopped workers; verify unknown-file wording, busy unmount and failed-import behavior.
- [ ] 3.3 Test daemon restarts, missing targets/credentials and duplicate hotplug events with private bus fixtures; verify no unchecked automatic resume or duplicate import.
- [ ] 3.4 Run Ubuntu host acceptance for local and available SSH/NFS profiles with real UDisks; verify the complete insert/import/verify/notify/unmount lifecycle and document results.
