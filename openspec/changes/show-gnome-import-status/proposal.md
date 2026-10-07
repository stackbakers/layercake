# Proposal

## Why

A background import must visibly distinguish transferred bytes, verified data and a removable card. A thin GNOME indicator can make those states accessible without duplicating the transfer engine.

## What Changes

- Add a GNOME Shell 50 extension for Ubuntu 26.04.1 on Wayland.
- Display source, destination, phase, transfer/verification counters, unresolved files and errors.
- Expose start, cancel, resume and eject actions only through the service API.
- Show indeterminate verification when byte progress is unavailable and success only after durable confirmation.
- Handle service absence, restart and extension disable/enable without affecting imports.

## Capabilities

### New Capabilities

- `gnome-import-status`: GNOME presentation and control of authoritative import-service state.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

GJS extension, session-bus client, packaging instructions and GNOME 50 acceptance tests. No independent jobs, filesystem access to media, shell execution, backend dependencies or claims of compatibility with untested GNOME releases.

Implementation prerequisites: `automate-media-imports`. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
