# Proposal

## Why

Users should not need to launch imports manually for every recognized card, and status must survive desktop UI restarts. A user service can orchestrate the existing safety engine and expose one stable control interface.

## What Changes

- Add `mdma daemon`, an opt-in systemd user unit and automatic imports only for configured source/profile matches.
- Coalesce hotplug events, discover already inserted cards, serialize source ownership and reconcile interrupted jobs.
- Expose versioned progress and the session-bus interface `org.mdma.Importer1`.
- Provide desktop notifications independently of the GNOME extension; make automatic regular unmount optional and disabled by default.

## Capabilities

### New Capabilities

- `import-service`: User-session import scheduling, D-Bus control, observable progress and notifications.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

User service, D-Bus adapter and worker supervision; reuse existing target implementations. SSH/NFS integration is tested once their changes are implemented; they are not hard dependencies for local-only automation. No copying inside the UI, source deletion or globally enabled USB ingestion.

Implementation prerequisites: `audit-imported-media`, `manage-removable-media`. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
