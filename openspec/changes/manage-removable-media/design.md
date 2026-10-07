# Design

## Context

Requires implemented verify-local-imports and its source claims. Ubuntu 26.04.1 offers a desktop device-management environment; the Debian development container currently lacks PyGObject and UDisks tooling. The current shell importer only accepts paths.

## Goals / Non-Goals

**Goals:** Bind manual import and removal actions to actual media and active workers.

**Non-Goals:** Automatic hotplug import, a background service, reader-wide power-off, root daemons or bypassing Polkit.

## Decisions

### UDisks2 adapter

Use optional PyGObject/Gio on the system bus for ObjectManager snapshots and UDisks2 Block, Drive and Filesystem interfaces. Keep the core CLI usable without these packages when operating on explicit local paths. Add devices and eject DEVICE; add --device DEVICE as a mutually exclusive source selector for scan/import so mdma can mount an initially unmounted source. DEVICE is the UDisks object path returned by devices, never an unvalidated shell argument.

Represent reader identity, block object, major/minor number, filesystem UUID, mount IDs, current media generation and volume label separately. USB storage remains discoverable even when its removable flag is false. A reader serial or copied filesystem UUID is not content identity. Re-resolve the current medium before opening files and invalidate the observation when UDisks reports removal or media change.

### Mount and claim lifecycle

For an unmounted selected filesystem, request ro through UDisks Filesystem.Mount. If denied or unsupported, report the reason and do not retry writable automatically. Preserve existing mounts and record whether mdma created the mount. Do not remount an existing filesystem. Core source stability checks remain necessary when another process can write an existing mount.

Extend source-claim resolution to canonical filesystem/device identity so alternate mount paths and CLI/service requests collide. Retain the claim across supervisor/worker lifetime; a supervisor restart cannot silently unlock a surviving worker. Active worker state and kernel/advisory lock state must agree before a claim is considered free.

If a user chooses a drive with multiple eligible filesystems, require an explicit filesystem selection rather than guessing which partition contains media. Device removal turns affected jobs into interrupted/error states, never completed imports.

### Ejection semantics

Resolve every mounted filesystem belonging to the requested medium, check mdma ownership and request ordinary UDisks Filesystem.Unmount for each. No force/lazy flags. Report per-filesystem outcomes; the medium is removable only when all relevant mounts are gone and all mdma source workers are stopped. Busy or denied mounts leave removal unsuccessful.

Never call Drive.PowerOff automatically: multi-slot readers can share power. Normal unmount is the promised operation. A backup may remain valid when unmount fails, and an unmounted card may still have unknown unbacked files. Expose backup coverage and removal readiness as distinct fields for later service/UI clients.

### Tests and installation

Introduce optional system dependencies python3-gi and the Gio introspection/runtime packages in desktop installation instructions. Use fake D-Bus services for deterministic events and permissions; use a separate Ubuntu VM/host with UDisks for real mounting and busy-unmount acceptance. Tests must cover swapped cards, duplicate UUIDs, nonremovable USB reports, multi-partition media and alternate-path ownership. Keep the container unprivileged by default.

## Risks / Trade-offs

- Hardware identifiers are incomplete -> combine observations and always rescan/reverify bytes.
- Desktop automounters can race mdma -> refresh state and preserve an existing mount; do not force remounts.
- Another process keeps the card busy -> show failed removal and leave the medium mounted.
- Worker remains in blocked I/O -> source claim remains held until real exit.

## Migration Plan

Manual path imports continue using the verified core. Device-based operations are additive and optional; no service is enabled by this change. Rollback removes device integration but preserves mounts not owned by mdma, job history and archives.
