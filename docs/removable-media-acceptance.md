# Removable-media acceptance

## Recorded result (2026-10-24)

`manage-removable-media` has deterministic snapshot/process regression tests
and a real private D-Bus wire-contract fixture. `make test-dbus` completed with
11 scenarios passed, no failures/skips. Its service is synthetic: no real
mount, Polkit authorization or hardware removal is exercised.

Real UDisks acceptance is **unavailable, not passed**. `make test-env
SUITE=desktop` observed Debian 13, no Wayland desktop session, no `gdbus`
executable, and no operator-confirmed reader/disposable media. There is no
configured Ubuntu desktop test environment in this workspace. Readiness's
successful report-generation exit code does not establish acceptance. Task
3.3 remains open until the actual Ubuntu/media scenarios below are executed.

## Required real fixtures

Use an Ubuntu 26.04.1 GNOME 50 Wayland host or VM with UDisks2, Polkit and
`python3-gi`/Gio available to the desktop interpreter. Keep the normal
unprivileged development container independent of the host buses/devices.
A VM needs separately authorized reader passthrough; this procedure does not
provision a VM, grant capabilities or change host device access.

Provide two disposable cards, a multi-partition card, and a multi-slot USB
reader with another slot actively mounted. Include supported media, sidecars
and at least one unknown file. For duplicate-UUID testing use disposable
pre-prepared media; never relabel production cards. Provide a writable
pre-existing mount, an initially unmounted filesystem, a busy filesystem,
and a normal test user whose mount/unmount request Polkit can deny. A local
initialized archive on supported durable storage and a test profile are
required for verified imports. Record OS/session/tool versions, selected
object paths, reader/slot associations, mount IDs/options, job IDs and command
results with the run evidence; omit credentials and private images.

## Procedure

1. Run `make test-env SUITE=desktop` inside the actual desktop session. Resolve
   missing prerequisites rather than treating report generation as a pass.
2. Run `make test-dbus` for the private-bus contract. Its result is separate
   from hardware acceptance. See `tests/udisks_dbus_fixture.py` for the exact
   synthetic contract; it serializes ObjectManager, Mount and Unmount over
   an isolated bus and checks there are no force/power-off calls.
3. Use `mdma devices --json`, then `scan --device OBJECT --profile NAME --json`
   and `import --device OBJECT --profile NAME --json` with current object
   paths. Check distinct reader, medium, filesystem and mount observations.
   An ambiguous drive must reject selection; an explicit partition must work.
4. On an unmounted card check that mdma's mount is read-only. Deny the mount
   request and confirm failure without writable retry. On a pre-existing
   writable mount confirm options are unchanged; change a source file during
   import and confirm no successful whole-card claim.
5. Swap cards in one reader between imports and during a disposable import.
   Confirm a fresh observation and interrupted job on changed media; a saved
   job must not resume against a replacement with a copied UUID. Repeat with
   a USB device that reports nonremovable.
6. Hold a source claim through another path (including a bind alias set up
   by the operator). Confirm the second entrypoint cannot read concurrently.
   Kill only a disposable test supervisor while a worker survives; confirm
   eject refuses until the worker actually exits. Do not remove lock files.
7. Run `mdma eject OBJECT --json` while a partition is busy, then with Polkit
   denial, then with one partition already unmounted. Confirm per-partition
   results and `removal.ready=false` whenever any mount/worker remains.
8. Release the busy handles and eject regularly. Verify every relevant mount
   is gone. The other slot must remain active; no Drive.PowerOff, force or
   lazy operation is permitted. The selected-media/whole-card backup result
   and unknown-file status must remain distinct from unmount success.
9. Record actual outcomes for every required `udisks.*` entry in
   `infra/desktop/checklist.json` using the existing checklist command in
   [test-environments.md](test-environments.md). Missing fixtures, denied
   access that prevents a scenario, and operator skips are unavailable or
   incomplete results, never passes. Unimplemented user-service/extension
   sections belong to their own changes and cannot be marked passed here.

The adapter follows the upstream [UDisks Filesystem API](https://storaged.org/doc/udisks2-api/latest/gdbus-org.freedesktop.UDisks2.Filesystem.html)
for the read-only request and regular unmount. A successful fake-service test
does not establish the real daemon's behavior or physical-media survival.
