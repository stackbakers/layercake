# Proposal

## Why

The shell importer mixes discovery, naming and copying, so users cannot inspect a reliable, read-only plan before writing. Establish a Python planning layer that accounts for media and sidecars and preserves the original filename in the destination.

## What Changes

- Introduce a Python 3.11+ package, argparse CLI, validated TOML profiles and read-only ExifTool integration.
- Add recursive inventory, media/sidecar grouping, explicit unknown-file reporting, capture-time rules and safe destination planning.
- Use `{taken:%Y/%m/%d}/{taken:%Y-%m-%dT%H-%M-%S}_{original_stem}.{ext}` by default; retain full original names in planned records.
- Expose `scan` and `import --dry-run`, including versioned JSON output.
- **BREAKING**: Replace the shell entrypoint without compatibility aliases; preserve the original script as an uninstalled historical reference. Real imports remain unavailable until the next change.

## Capabilities

### New Capabilities

- `media-import-planning`: Read-only media discovery, grouping, configuration and deterministic destination planning.

### Modified Capabilities

None. This capability is introduced in its own change; prerequisite contracts are consumed without redefining them.

## Impact

New Python package, CLI, fixtures and development checks; local ExifTool dependency. Add core test/build tools to the development environment during implementation. No copy engine, SSH, device service, thumbnails, timelapse changes or git-annex integration.

Implementation prerequisites: none. Planning-complete prerequisites are not implemented prerequisites. Apply and verify prerequisite changes first; read their delta specs if they have not yet been archived into main specs.
