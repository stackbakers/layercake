# Design

## Context

Requires implemented audit-imported-media and manage-removable-media. Their transitive prerequisites supply the verified engine, journal, source claims and progress model. SSH/NFS changes are optional feature dependencies for a local-only daemon; the agreed delivery order implements and tests them before full desktop acceptance. Ubuntu 26.04.1 with GNOME 50/Wayland is the target session.

## Goals / Non-Goals

**Goals:** Coordinate jobs, expose reliable control and notify users while sharing all safety decisions with the core.

**Non-Goals:** Root operation, blanket USB auto-ingest, source deletion, a second copy engine or GNOME-specific UI code.

## Decisions

### User-session scheduler

Implement mdma daemon with a Gio/GLib event loop, UDisks subscriptions and supervised core worker processes. Own one well-known session-bus name; a second daemon exits clearly. Provide an opt-in systemd --user unit tied to the graphical session, with Restart=on-failure. Do not enable it during package installation; no lingering/root service is required.

Profiles specify explicit source selectors (filesystem UUID and optional reader identity) and auto_import=false by default. Require exactly one enabled matching profile; multiple matches are an actionable error. A UUID match authorizes profile selection, never content trust.

Debounce events for 500 ms and resolve a fresh device snapshot before scheduling. Enumerate already present devices on startup. Record insertion generation and completed inventory identity so event bursts do not endlessly retrigger an unchanged card. Queue different cards in observation order with default one running job; configurable concurrency still honors per-source claims.

On restart reconcile journal, actual media and active worker claims before exposing resumable jobs. Never start a replacement while the former worker survives. Incomplete recovered jobs require explicit Resume; a newly observed eligible insertion can auto-start. Network retries use the core retry policy; exhausted retries, missing credentials and missing targets are explicit actionable states rather than infinite hidden retries.

### Versioned D-Bus contract

Use bus name and interface org.mdma.Importer1 and object path /org/mdma/Importer1. All methods accept uint32 api_version; support version 1 and reject others with a named error. Use typed arguments and JSON strings for versioned snapshots, avoiding arbitrary executable options.

| Method | Additional arguments | Result |
| --- | --- | --- |
| ListDevices | none | JSON device snapshot |
| ListJobs | none | JSON job summaries |
| GetJob | string job_id | JSON job snapshot |
| StartImport | string device_id, string profile | string job_id |
| Cancel | string job_id | JSON acknowledged snapshot |
| Resume | string job_id | string job_id |
| Eject | string device_id | JSON removal result |

Signals: JobChanged(uint32 version, string job_id, uint64 sequence, string snapshot_json) and DevicesChanged(uint32 version, string snapshot_json). Persist per-job event sequence with job observations; clients refresh full snapshots after reconnect. Reject unknown jobs/devices, unsafe state transitions and incompatible versions with stable named errors (InvalidRequest, UnsupportedVersion, Busy, Unavailable).

Snapshots include schema_version, job_id, phase, outcome, source/target display identifiers, file/byte counters with nullable totals, issues, coverage, last_verified_at, worker/cancellation state and permitted actions with reasons. Device snapshots include can_eject, can_start, available_profiles (configured names and display labels) and removal state independently of backup coverage. These fields let the extension render its start selector without reading configuration files or inventing another API. Do not expose credentials or raw shell configuration.

### Progress and worker lifecycle

Use core ProgressEvent v1 over worker pipes. Distinguish scanning, source hashing, copying, target verification and finalization; total size discovery can be indeterminate. A copy byte count reaching total does not set completed. Job outcomes are completed, completed_with_issues, waiting, failed, interrupted, cancellation_pending or cancelled. Final success requires all selected groups and receipts confirmed; unknown/excluded files yield completed_with_issues.

Throttle routine progress to at most four updates per second; deliver state changes/errors immediately. Cancel requests cooperative termination and escalates worker stop only within the core's safe lifecycle. Keep cancellation_pending and source claims until actual exit is observed, including blocked NFS workers. No successful Eject response before regular unmount completes.

### Notifications and automatic unmount

Use org.freedesktop.Notifications from the daemon, independently of the extension. Missing notification service affects presentation only. Notify on actionable failures and final results; do not notify per file.

auto_unmount=false by default. If enabled, request normal device-layer eject only after successful selected-media completion, confirmed receipts and terminated workers. Unknown files remain in the completion message and prevent whole-card wording but do not by themselves prevent regular unmount. No auto-unmount on transfer/verification failure. Report backup success and unmount failure separately.

### Packaging and acceptance

Use a user venv with system-site-packages for the desktop install so distro-provided PyGObject/Gio remains available; the core still uses a normal venv without desktop extras. Unit ExecStart refers to the installed mdma executable through an explicit installation template. Add installation/uninstallation instructions and keep user configuration/state on removal.

Test against private D-Bus sessions, simulated UDisks/notification services and real worker subprocesses. Test service death and surviving workers, duplicate events, existing cards at startup, ambiguous profiles, unavailable targets/authentication, notification absence and opt-in eject. Run final Ubuntu host tests with real UDisks and all implemented target types.

## Risks / Trade-offs

- Service restart may leave worker ownership ambiguous -> reconcile before resume and never clear claims blindly.
- User session controls agent/bus availability -> report waiting/failure without prompting invisibly.
- Desktop event storms -> debounce and insertion identity; safety checks remain current at job start.
- Process isolation adds IPC -> reuse one versioned event model and authoritative snapshots.

## Migration Plan

Ship the service disabled, verify manual import first, then let the user configure explicit automatic profiles and enable the user unit. Upgrade database schemas through the core migration mechanism. Rollback disables the unit without terminating workers dishonestly or deleting journals/archives.
