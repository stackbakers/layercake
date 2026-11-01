# Tasks

Implementation prerequisites: `verify-local-imports`. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Device adapter and identity

- [x] 1.1 Add optional PyGObject/Gio loading and UDisks2 object discovery; verify explicit path imports still work without desktop dependencies.
- [x] 1.2 Implement devices output and the --device source selector with separate reader/media/mount identities; verify reader reuse, duplicate UUIDs and USB nonremovable reports.
- [x] 1.3 Reject ambiguous multi-filesystem device selection; verify explicit filesystem selection is required.
- [x] 1.4 Document device identifiers and optional desktop installation; verify the documented selection flow on test snapshots.

## 2. Mounts and source ownership

- [x] 2.1 Implement requested read-only mounting and preservation of existing mounts; verify mount denial causes no silent writable retry.
- [x] 2.2 Extend core source claims to canonical device/mount identity and surviving workers; verify CLI/service-style requests through alternate paths cannot race.
- [x] 2.3 Handle removal/media-generation changes during import; verify jobs become interrupted rather than confirmed.
- [x] 2.4 Document mount ownership and source-stability limits; verify examples distinguish mdma-created and pre-existing mounts.

## 3. Regular eject and host acceptance

- [x] 3.1 Implement eject across relevant medium filesystems without force/lazy flags or reader power-off; verify busy, permission-denied and partially unmounted cases.
- [x] 3.2 Expose independent backup coverage and removal status; verify unknown files and failed unmounts cannot produce misleading messages.
- [ ] 3.3 Run fake-D-Bus regression tests and actual UDisks tests on Ubuntu with disposable media; verify swapped cards, active workers and multi-slot readers.
  Partial hardware results from 2026-10-25 through 2026-10-31 and remaining fixture/test gaps are recorded in [removable-media acceptance](../../../docs/removable-media-acceptance.md). On 2026-10-27 the operator deferred multi-slot acceptance from the current continuation; it is not passed. Multi-partition selection/eject, same-UUID/same-path replacement rejection and retained ownership by a surviving production transfer worker passed. The worker test used a local target and does not establish NFS-outage behavior. Card A's serial and card B's label were restored. Fixed-media USB discovery and explicit adapter selection passed with kernel RM=0, UDisks MediaRemovable=false and Removable=true. The follow-up evidence is curated with source/output hashes; the operator checklist contains six passed entries and five absent outcomes. The deferred multi-slot case, checklist completion and unresolved hardware observations remain open; the USB-only fallback with neither removable flag truthy has snapshot coverage rather than a hardware result.
- [x] 3.4 Record real host/VM acceptance and fixture requirements; verify unsupported/unavailable environments are reported rather than counted as passes.
