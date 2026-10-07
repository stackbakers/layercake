# Proposal

## Why

USB readers and inserted cards have different identities and lifecycles. Reliable source selection and removal need device-aware operations that cannot confuse an old card, an active job or an unsuccessful unmount with a completed import.

## What Changes

- Add UDisks2 discovery, `devices` and `eject` with explicit device/medium/mount identities.
- Prefer read-only mounting for mounts created by mdma and preserve pre-existing mount configuration.
- Prevent concurrent mdma jobs from owning the same source across CLI and future service clients.
- Perform regular unmount only after source access has stopped; expose backup and removal states separately.

## Capabilities

### New Capabilities

- `removable-media`: Removable-medium discovery, safe source ownership and regular unmount.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

Optional PyGObject/Gio integration with UDisks2 and host/VM tests. No hotplug-triggered imports, user service, automatic power-off of shared readers or GNOME extension.

Implementation prerequisites: `verify-local-imports`. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
