## Why

A project can record the latest Copier release while retaining older template rules. A translated copy can look like a project customization and cause upstream approval updates to be dropped.

## What Changes

- Review upstream changes against the old template, the starting project and the target template.
- Accept upstream changes over equivalent translations and preserve genuine project changes. Ask when a substantive overlap is unresolved.
- Support an explicit audit and correction of an already recorded release without rerunning Copier update.

## Capabilities

### Modified Capabilities

- `template-updates` defines how to verify semantic adoption of a release.

## Impact

Updates the delivered `template-update` instructions. Copier, the checker, protected paths and existing project approvals retain their current interfaces.
