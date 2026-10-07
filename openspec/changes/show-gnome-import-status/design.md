# Design

## Context

Requires implemented automate-media-imports with its version-1 D-Bus contract. No desktop UI currently exists in the repository. The supported deployment is Ubuntu 26.04.1, GNOME Shell 50 and Wayland; GJS/GNOME are absent in the development container.

## Goals / Non-Goals

**Goals:** Present authoritative progress and actions without implementing any transfer or integrity logic.

**Non-Goals:** Filesystem media access, shell commands, privileged actions, supporting untested GNOME versions or making daemon operation depend on the extension.

## Decisions

### Thin GJS client

Implement a standard ES-module GNOME extension, UUID mdma@mdma.local, with metadata declaring shell-version 50. Use a Gio.DBusProxy for org.mdma.Importer1 at /org/mdma/Importer1, using the exact methods and signal fields in the prerequisite design. Do not use a generic tray protocol dependency: a native panel indicator permits explicit phase/state presentation.

On enable, watch service ownership, fetch device/job snapshots and subscribe to signals. Reconnect by fetching complete state, never by assuming every signal was received. Ignore out-of-order sequence updates and unsupported protocol versions; show a clear incompatibility state instead of guessing.

### Presentation and actions

A top-panel icon and concise phase label open a menu of active/recent jobs, their source and target, counts, current issues and allowed actions. Separate copying and verification counters. Show a spinner/indeterminate bar when the service provides no denominator or remote hash progress. Overall completion is driven only by the service outcome and durable confirmation, not arithmetic over sent bytes.

Offer start through the service-provided device list and configured available profiles. Cancel, resume and eject are enabled only when the snapshot says they are permitted. The service revalidates each request, so stale UI permission never overrides safety. Display acknowledged cancellation_pending rather than immediately showing cancelled.

Show backup coverage and unmount status independently: completed_with_issues is not all-data-saved, and a verified job with failed unmount is not removable. Present errors in a details section without implementation-only jargon in the main flow.

Use plain text labels, escaped display strings and accessible names. Never interpret receipt, filename or error strings as markup. Localize user-visible strings, providing German and English initial strings. Coalesce routine redraws and retain immediate error/state updates. Desktop notifications remain owned by the daemon to avoid duplicates.

### Lifecycle and packaging

Track every signal connection, timeout, proxy and panel object. disable disconnects/destroys them and never invokes Cancel or kills the daemon. Service disappearance changes the indicator to unavailable and preserves no misleading success badge. Reappearance refreshes a complete snapshot.

Package an extension zip and document user installation/enabling; do not enable it automatically. Keep service installation separate so CLI/notifications continue working when the extension is absent. No update to Ubuntu's built-in extensions is required.

### Acceptance

Use mocked service snapshots for rendering/state tests and a real GNOME 50 Wayland session for final acceptance. Cover every phase, no-byte-progress verification, unknown files, busy unmount, cancellation pending, many progress events, unavailable service and disable/re-enable during a live import. Confirm accessible labels and no duplicate panel objects or signal handlers.

The development container can validate JS/static assets where tooling permits, but it cannot substitute for a running supported shell. Record host acceptance separately and do not advertise older/newer shell compatibility by adding unchecked version numbers.

## Risks / Trade-offs

- GNOME API churn -> target one tested major version and use the documented extension APIs.
- Signal loss/reordering -> authoritative snapshots and monotonically sequenced job observations.
- User mistakes transferred for verified -> distinct labels/counters and service-driven completion only.
- Frequent updates impact shell responsiveness -> throttled redraws and lightweight widgets.

## Migration Plan

Install after manual and automatic daemon acceptance. Enable for the user, exercise one harmless fixture import and test disable/re-enable. Rollback disables/removes only the extension; jobs, notifications, journals and archive data remain owned by the service/core.
