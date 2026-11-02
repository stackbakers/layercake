# Removable-media acceptance

The user has explicitly confirmed that the previously open hardware acceptance
prerequisite is complete for the automation assignment. This is a user
confirmation, not a new test result; the historical observations and their
documented limitations below remain unchanged.

## Recorded result (updated 2026-11-01)

Real UDisks acceptance is **partially completed**. An operator ran the tests
below on a physical Ubuntu desktop during 2026-10-25 through 2026-10-31 and
provided the reports and terminal output. The single-partition import,
removal, observed card replacement, mutation and Polkit cases behaved as
described below. Task [3.3](../openspec/changes/manage-removable-media/tasks.md)
remains open: the multi-slot case is deferred and other outstanding scenarios
are not covered by these results. Multi-partition acceptance was completed
in the continuation below.

The earlier 2026-10-24 readiness result came from the Debian development
container, where real desktop acceptance was unavailable. It does not
describe the subsequently tested Ubuntu host. Readiness report generation
never establishes feature acceptance.

### Environment and evidence provenance

The operator reported Ubuntu 26.04.1 LTS, GNOME Shell 50.1, Wayland and
Python 3.14. `gdbus`, `udisksctl` and Gio were available. Tests ran directly
on the physical host using `.venv-desktop`, two Sony-formatted disposable
exFAT SD cards and a USB reader with one usable SD slot. The local archive
was on ZFS; target initialization reported hardlink, file-fsync and
directory-fsync support. State was isolated with `XDG_STATE_HOME` beneath
the acceptance directory. No container bus/device passthrough was used.

Initial tests used `0dedc748c4b8468178495b91c85f65fddf4c5a40`.
The removal fix and subsequent tests preserved in the original bundle used
`b9dc8b311f2899c301f8112bea01148b2d39c004`. The submitted repository snapshot
records the latter revision and a clean working tree; this is a final
snapshot, not a per-run revision record for the earlier reports.

The operator supplied `mdma-acceptance-evidence.tar.gz` with SHA-256
`0ce9ee041581153c02f0500486bc5631c700a2013b4ba70f262039dfb6f2029f`.
It contains `revision.txt`, `git-status.txt`, `checklist-state.json` and a
nested `acceptance-reports.tar.gz` with 64 evidence files. All 35 nonempty
JSON reports parsed successfully; four JSON files are empty for failed or
denied operations. References below are relative to the acceptance directory
inside the nested archive. A [curated evidence selection](acceptance/manage-removable-media/2026-10-27/README.md)
is preserved with this documentation. Its manifest maps sanitized reports
and derived summaries to original members and records both sets of hashes.
The raw bundle remains outside version control; retain it separately if
original, unredacted reports or omitted fields are needed.

The [follow-up selection](acceptance/manage-removable-media/2026-11-01/README.md)
preserves the continuation reports supplied on 2026-11-01, including the
original private-D-Bus report, a newer operator checklist and packaging-time
environment capture. Its manifest records the follow-up bundle hash and
original/curated member hashes. Full configuration, media and state databases
remain excluded. Packaging-time versions/revision do not replace per-run
records or the earlier operator transcript.

`make test-dbus` reported 11 scenarios passed, no failures/skips, at the
initial revision. The supplied original report confirms those results. Its
internal run ID is `20261025T225746Z-4fec0068`; the transcript printed the outer
path `test-results/20261025T225744Z-1cdb84dd-dbus/report.json`.
That service is synthetic: it does not exercise real mounts, Polkit or
physical removal. Desktop readiness found the UDisks prerequisites available;
missing user-service and GNOME-extension implementations belong to separate
changes and were not accepted by this run.

### Hardware observations and report index

| Case | Observed result | Evidence relative to acceptance directory |
| --- | --- | --- |
| Existing mount and import | Scan completed with six media files, eight unknown entries and one unsupported entry. Import completed with 6/6 files and 3/3 groups confirmed; exit 4 reflected incomplete whole-card coverage. The existing `rw` mount was preserved. | `scan-existing-mount.json`, `import-existing-mount.json`; mount options and exit codes in transcript |
| Initially unmounted source | mdma created the mount (`mount_created_by_mdma=true`); the operator observed `ro` options. | `scan-mdma-mount.json`; mount options in transcript |
| Busy and regular eject | Busy unmount returned exit 3 and `ready=false`. Releasing the busy handle allowed regular unmount and `ready=true`; `findmnt` then found no mount. | `eject-busy.json`, `eject-success.json` |
| Saved job against replacement | Resuming card A's job against B returned `interrupted`, zero confirmed media and a generation-change issue. Both cards reported empty UUIDs; this was not a copied-UUID fixture. | `devices-card-a.json`, `devices-card-b.json`, `resume-card-a-on-b.json` |
| Alternate path and surviving helper | A held claim blocked scan through a symlink and blocked eject. After the supervisor exited, a forked helper retaining the claim and an open source-directory handle still blocked eject; after helper exit, the claim and normal eject became available. | `scan-claimed.stderr`, `eject-claimed.json`, `worker-survival.8QV84X/eject.json`, `worker-survival.8QV84X/eject-after-worker.json`; helper code and claim reacquisition in transcript |
| Removal after publication | With the import paused after its first file publication, removing the card and releasing the barrier produced exit 3, structured `interrupted` JSON and a persistent interrupted journal: 18 selected files failed, nine groups incomplete. | `removal-retest.mzvU1j/import.json`, `import.exitcode`, `status-after-removal.json`, `devices-after-removal.json` in that directory |
| Replacement during import | A witnessed empty slot separated A and B. Media generation and mount ID changed despite reuse of the device node and mount path. Releasing the barrier produced exit 3 and `interrupted`; all six selected files failed and three groups remained incomplete in the journal. | `swap-retest.9A6G2c/`: `devices-before-swap.json`, `devices-slot-empty.json`, `devices-after-swap.json`, `import.json`, `import.exitcode`, `status-after-swap.json` |
| Mutation on existing writable mount | A dedicated JPG copy on the card was imported through an explicit directory path. Bytes were appended after publication, before continuation. Final verification detected the change: exit 3, `incomplete`, 0/1 confirmed files/groups; journal entry failed, group incomplete. The mount remained `rw`. | `mutation.NnKlpY/`: `source-before.sha256`, `source-after.sha256`, `import.json`, `import.exitcode`, `status-after-mutation.json`; mount options in transcript |
| Mount denied by Polkit | A temporary rule denied this user's requests for the selected partition/reader. Scan returned exit 3 with `NotAuthorized`; no mount remained. | `scan-mount-denied.stderr`, `scan-mount-denied.exitcode`; empty mount query in transcript |
| Unmount denied by Polkit | After a root-owned `ro` mount, unprivileged eject returned exit 3 with `NotAuthorized`, filesystem failure and `ready=false`. The mount remained. | `eject-polkit-denied.json`, `eject-polkit-denied.exitcode`; mount ownership/options in transcript |
| Polkit cleanup and normal operation | The operator regularly unmounted the root-owned mount and removed the temporary rule. A subsequent unprivileged `ro` mount and mdma eject succeeded: exit 0, `ready=true`, no remaining mount. | `mount-after-polkit.txt`, `eject-after-polkit.json`, `eject-after-polkit.exitcode`; cleanup and final mount query in transcript |

The removal retest job was `1859f907-9bc2-4b9d-bd22-5e7c2a71b2ea`;
the successful replacement test job was
`6c9f480a-60a4-493b-a52e-0dc89748a4b6`;
the mutation job was `ee8b794e-8e20-45c8-874d-b67429b0aa37`.
The mutation event history includes an earlier `group-confirmed` event,
followed by final verification invalidating the group. Its final result and
journal are incomplete, not successful. A historical `last_verified_at`
timestamp in any of these journals does not restore a current confirmation.

### Checklist coverage and outstanding work

This table maps the observations to `infra/desktop/checklist.json`; it does
not replace or silently update the operator's stored checklist. The initial
`checklist-state.json` contains two passed entries. The follow-up snapshot
contains six: `udisks.claim.worker`, `udisks.eject.denied`,
`udisks.insert.multi-partition`, `udisks.mount.denied`,
`udisks.mount.existing` and `udisks.readonly.enforced`. Five scenario IDs
remain without stored outcomes, including the deferred multi-slot case. Missing prerequisites and partial results must
not be converted to passes just to complete the section.

| Scenario | Coverage from this run |
| --- | --- |
| `udisks.insert.single-partition` | Passed: discovered, scanned and imported; an mdma-created mount was observed read-only. |
| `udisks.insert.multi-partition` | Passed in the continuation: a two-partition card rejected ambiguous reader selection; explicit partition selection scanned and mounted only the selected filesystem. |
| `udisks.insert.multi-slot` | Deferred by the operator on 2026-10-27: no reader with a second simultaneously active slot. Excluded from the current continuation, not passed. |
| `udisks.card.swap` | Passed for physical replacement between imports, during an import with a witnessed empty slot, and for same-UUID replacement with the original source path present. The controlled follow-up explicitly rejected the changed media/mount generation. |
| `udisks.readonly.enforced` | Passed in the continuation below: mdma-created `ro` mount, complete scan, stable medium and no increase in device or partition write/discard counters during the measured interval. |
| `udisks.mount.denied` | Passed: real Polkit denial, failed scan and no resulting mount. |
| `udisks.mount.existing` | Passed: existing writable mount preserved and source mutation detected. Mutation used the explicit-directory import path on that mount. |
| `udisks.claim.worker` | Passed for source ownership: symlink/bind aliases and a surviving production transfer worker retained the exclusive claim; Eject refused until the worker exited. The transfer worker used a local target; no NFS outage was exercised. |
| `udisks.eject.busy` | Passed: busy regular unmount refused; after releasing the handle, regular eject succeeded. |
| `udisks.eject.denied` | Passed across the initial and continuation runs: real Polkit denial, eject with an already-unmounted partition, and a multi-partition busy failure all reported the appropriate removal state. |
| `udisks.coverage.independent` | Passed: confirmed selected media with unresolved unknown/unsupported entries did not claim whole-card coverage; eject reported backup coverage as `not_checked` independently of removal success. |

The fixed-media USB follow-up below passed discovery and explicit adapter
selection with kernel `RM=0` and UDisks `MediaRemovable=false`; UDisks
`Removable` was true. Before closing task 3.3, resolve the deferred required
multi-slot case, record all required checklist outcomes and reconcile the open observations below. Preserve the distinction
between the synthetic D-Bus contract and real hardware results.
User-service/extension acceptance remains outside this change.

### Continuation scope (2026-10-27 through 2026-10-31)

The operator explicitly deferred only the multi-slot-reader case. Continue
the other outstanding scenarios. This deferral does not change the required
scenario in the shared checklist, retrospectively change the preserved
checklist snapshot, or establish full acceptance of the original task 3.3.

The `provision-vm` skill's current Ubuntu dry-run provides an installation VM
with a system disk and a browser console. It does not install the guest OS,
pin the requested Ubuntu desktop release, provision an automated guest login,
or attach additional virtual USB test media or a physical reader. That stock
configuration alone is insufficient for unattended completion of the
remaining UDisks scenarios. No VM was started for this continuation.

Continue on the existing Ubuntu host unless a separately configured VM test
environment is prepared. Real UDisks tests with disposable virtual media can
cover device-selection and filesystem cases, but do not establish physical
reader-event behavior or explain the rapid-swap/suspend observations. Record
that distinction for any later VM results. Any repartitioning, bind-mount
setup, NFS provisioning or VM device access requires its concrete authorized
setup; the previous temporary Polkit-rule approval does not authorize those
operations.

#### Read-only scan with block-I/O counters

At operator-reported host revision `f4cfb2e`, an initially unmounted card was
scanned through its explicit UDisks filesystem selector. The scan returned
exit 4 with a complete inventory; `mount_created_by_mdma` was true and
`findmnt` reported `ro`. Reader, device number and media generation were
unchanged before and after the scan. Both the whole-device and partition
`/sys/class/block/*/stat` counters showed zero increases in completed writes,
sectors written, completed discards and sectors discarded. No block writes
or discards were observed during that interval.

The operator supplied the printed results in the continuation transcript.
The host records are in acceptance subdirectory `readonly-counters.5OwPCV`
(`revision.txt`, `devices-before.json`, `devices-after.json`, the four
`*.stat` snapshots, `counter-deltas.json`, `scan.json`, `scan.exitcode`,
`scan.stderr` and `mount.txt`). They are preserved in the follow-up selection above; scan plans are
projected to sanitized summaries.
The preserved historical checklist snapshot remains unchanged.

#### Bind-mount alias and source ownership

The operator created a bind mount of the read-only source. Both paths
reported the same device number (2081) and root inode (1), with `ro` mount
options. While a separate process held `claim_source()` on the original
path, an independent CLI scan through the bind alias returned exit 3 and
`source busy`. After the holder released its claim, a new claim through the
bind alias succeeded. Regular unmount of the alias left no alias mount
(`findmnt` exit 1), while the original source mount remained present and
read-only. The bind-alias case is passed; the production transfer worker
follow-up is recorded below.

These results are operator-supplied continuation transcript evidence. The
host's `bind-test-current` pointer identifies the run directory containing
`revision.txt`, `bind-mount.txt`, `source-identity.txt`, `scan.json` (empty on
the refused scan), `scan.stderr`, `scan.exitcode`, `claim-after-release.txt`,
`bind-after-unmount.txt`, `bind-after-unmount.exitcode` and
`original-mount-after-cleanup.txt`. These files are preserved in the follow-up evidence manifest.

#### Multi-partition selection and regular eject

With explicit operator approval, the inserted disposable card was
repartitioned into two 512-MiB FAT32 filesystems, labeled `MDMA_P1` and
`MDMA_P2`, with UUIDs `A11C-E001` and `A11C-E002`. Its previous filesystems
and files were not preserved on the card. The preparation script temporarily
disabled GNOME automount and restored its previous settings on exit.

| Step | Operator-observed result |
| --- | --- |
| Scan by reader selector, both filesystems unmounted | Exit 3, explicit multiple-filesystems error, both filesystems still unmounted. |
| Scan by partition 1 selector | Exit 0, complete empty inventory, no planned files or issues; mdma created an `ro` mount for partition 1 only. Partition 2 remained unmounted. |
| Eject by the already-unmounted partition 2 selector | Exit 0, both filesystems included as `unmounted`, `ready=true`; both mount queries returned exit 1. |
| Both filesystems mounted `ro`, a second shell's working directory on partition 2 | Eject by partition 1 returned exit 3. Partition 1 was unmounted, partition 2 failed with `DeviceBusy` and remained mounted; `ready=false`. |
| Release the busy shell's working directory, retry by the now-unmounted partition 1 selector | Exit 0, both filesystems `unmounted`, `ready=true`; neither partition remained mounted. |

These results complete the multi-partition selector and partially-unmounted
eject cases. They do not exercise a second reader slot or a surviving
transfer worker. The host evidence directory is `multipartition.3gRX6N`,
identified by `multipartition-test-current`. It contains preparation logs
and `revision.txt`, the `scan-ambiguous.*` and `scan-partition-1.*` reports,
the `eject-partially-unmounted.*`, `eject-busy-partition-2.*` and
`eject-after-busy-release.*` reports, plus accompanying device snapshots and
per-partition mount-query results. These follow-up files are preserved in the follow-up evidence manifest. The historical checklist
snapshot remains unchanged.

#### Same-UUID replacement and serial restoration (2026-10-28)

The operator authorized changing card A's exFAT volume serial and restoring
its original value. The original `0x00000000` was saved before the write;
the temporary serial `0xA11CE001` made UDisks report UUID `A11C-E001`, matching
partition 1 of the prepared card B. A new card-A import job,
`0116ac5b-8bd6-48c3-a3e0-cef84dfc5845`, completed with 6/6 selected files
and 3/3 groups confirmed (exit 4, whole-card coverage false).

After regular eject and physical replacement by B, UDisks again reported
`A11C-E001` on the same reader and device node, with changed media generation.
Resume returned exit 3, structured `interrupted` JSON, zero confirmed files
and groups and no progress events. The journal recorded all six selected
files failed and all three groups incomplete. Its verification timestamp
remained historical.

The concrete issue was that the old source root was unavailable: A had
mounted at the UUID-derived path, while B's partition mounted at a
label-derived path. The filesystems also differed in type and size. This run
shows safe refusal of this physical same-UUID replacement, but does not
isolate rejection when UUID and source path are both reused. Do not describe
this first result as an explicit generation-mismatch error.

Card A's serial was then restored to `0x00000000` and directly read back.
Post-restoration discovery reported an empty UUID and no mounts on A.
No differences in the saved/restored GNOME automount settings were reported
by the operator. The original serial backup remains in the evidence directory.

For the controlled follow-up, the operator separately authorized removing
card B partition 1's label and later restoring it. After label removal and
physical reinsertion, B reported the same reader, device node, device number,
UUID, empty label and UUID-derived mount path as the saved card-A source.
The source root was present and `stat` reported device 2081/inode 1. B's
media-detection time was `1793199202869009` and its mount ID was 9494; the
corresponding card-A observation had `1793187539297463` and mount ID 9719.
Filesystem type and partition capacity still differed between the cards.

Resuming the same job in this controlled state returned exit 3 with the
explicit issue `source medium or mount generation changed; create a new
plan`. The result was `interrupted`, with zero confirmed files/groups and
no progress events. The journal retained six failed selected files and three
incomplete groups. This completes the same-UUID/same-source-path replacement
case: no missing-root error was needed to reject B.

Afterwards both B filesystems were regularly unmounted (`ready=true`).
The original label `MDMA_P1` was restored and directly read back; the volume
ID remained `a11ce001`. Thus card A's original serial and card B's original
test label were restored. At the start of the 2026-10-31 worker test, the
operator's mount queries again showed both restored labels, `MDMA_P1` and
`MDMA_P2`, as their mountpoint names. The fixture preparation also verified
partition 1's label, UUID, capacity and source-mount device.

The preparation helper initially stopped before writing when unprivileged
`lsblk` did not report the filesystem type after unmount. It was changed to
use the exFAT tool's signature check. A subsequent serial read with
exfatprogs 1.3.2 printed a valid value but returned exit 1. The helper handled
only that exact version/status/output combination with empty stderr; other
read failures and all write failures remained fatal. Both initial failures
preceded the serial change. The serial-setting and restoration outputs were
subsequently confirmed by the operator.

The host evidence directory is `uuid-replacement.yUwwx4`, identified by
`uuid-test-current`. It contains `original-serial.txt`, preparation attempts
including `serial-attempt.Zsh0PO`, restoration attempt
`restore-attempt.1ABzaT`, the `devices-card-a-same-uuid.json`,
`devices-card-b-same-uuid.json`, `import-card-a.*`,
`resume-card-a-on-b-same-uuid.*`, `status-card-a-before-swap.json`,
`status-after-same-uuid-resume.json`, `devices-card-a-restored.json` and
`automount-after-restore.txt` records, plus eject reports. The controlled
follow-up added `label-reset-attempt.VoHe0k`,
`devices-card-b-same-path.json`, `resume-same-uuid-same-path.*`,
`status-after-same-path-resume.json` and
`label-restore-attempt.7jGJ6N`. These files are preserved in the follow-up evidence manifest.

#### Production transfer worker retaining source ownership (2026-10-31)

The operator prepared a dedicated 1-MiB deterministic source file on card B
partition 1 and an empty staging file in a local host directory. The helper
used the production `NfsWorkerSupervisor` and `stage_worker`. In the forked
child only, it wrapped the production source-chunk iterator with a bounded
operator barrier after the first real read. The worker retained the actual
source descriptor and staging descriptor while paused. No application source
code was changed for this test.

After reading 262144 bytes, the supervisor reported
`cancellation_pending=true`. The disposable test controller detached its
source claim without unlocking and exited. An independent helper invocation
confirmed that the controller was gone, the same worker was alive, the actual
source descriptor remained open and a new source claim was refused. Process
identities were checked using PID and Linux process start time.

Real UDisks eject then returned exit 3 with `source is already claimed`, an
empty filesystem-outcome list and `ready=false`: no filesystem unmount was
attempted. Both card partitions remained mounted. A subsequent independent
check still found the worker alive with its source descriptor and claim.

After the operator released the barrier, the worker exited, the source claim
became available and the source file's SHA-256 was unchanged. The local
staging file contained 262144 bytes; `backup_confirmed` remained false.
The worker-finished report records `BrokenPipeError` when reporting to the
exited controller. Staging after controller loss was not accepted as a
completed import. Regular eject then returned exit 0, listed both filesystems as unmounted and reported
`ready=true`; both mount queries returned exit 1.

This completes the source-ownership/blocked-worker hardware case. The target
was local, so this is not an NFS outage, kernel D-state, NFS persistence or
end-to-end NFS-backend acceptance result. Those storage-specific properties
remain separate from this change's requirement to retain ownership while
workers can still access the source.

The operator supplied these results in the continuation transcript. Host
evidence is in `transfer-worker.BG8rjK`, identified by
`transfer-worker-test-current`: `fixture.json`, `revision.txt`,
`devices-before.json`, the executed `helper.py`, `controller.json`,
`worker-ready.json`, `check-before-eject.json`, `check-after-eject.json`,
`eject-while-worker.*`, `worker-finished.json`, `after-release.json`,
`release.exitcode`, `eject-after-worker.*` and per-partition mount-query
records. These files are preserved in the follow-up evidence manifest; the executed
helper is sanitized audit text (`helper.py.txt`). The generated source and partial staging file
were retained as test fixtures; the final state has no owning worker or
remaining card mount. The historical checklist snapshot is unchanged.

#### Fixed-media USB discovery and explicit selection (2026-10-31)

An external USB HDD of approximately 3.6 TiB reported kernel `RM=0` and was
listed by `mdma devices --json`. The operator then selected its whole-device
filesystem explicitly using the production `UDisks.select()` adapter method.
The collected drive properties were `ConnectionBus="usb"`,
`Removable=true`, `MediaRemovable=false`; the kernel removable value was 0.
Explicit selection returned the expected filesystem observation and existing
mount. No difference between the before/after mount snapshots was reported.

This passes discovery and explicit selection of the observed fixed-media
USB device. The test only queried device/mount metadata; it did not scan or
import the HDD's contents or request mount/unmount operations. The serial,
label and filesystem UUID of that unrelated HDD are intentionally omitted
from this narrative and must be sanitized in any curated reports.

Because `Removable` was true, this hardware run does not isolate the
USB-connection fallback when neither UDisks removable flag is truthy. That
case is represented by the deterministic snapshot in
[test_removable.py](../tests/test_removable.py),
`DiscoveryCase.test_usb_nonremovable_and_separate_identities`, with
`Removable=false` and an absent `MediaRemovable` property. Do not describe
the HDD as having both UDisks removable flags false.

The host's `usb-nonremovable-test-current` pointer identifies the run
directory containing `revision.txt`, `selection-and-properties.json`,
`mount-before.txt` and `mount-after.txt`. These files are preserved in the follow-up evidence manifest with unrelated
HDD identifiers replaced by roles.

### Failures, retests and unresolved observations

- The original card-removal run failed with a missing-source error, exit 2,
  empty JSON and a journal job left `running`. The operator's read-only
  database inspection recorded job `d80c93ac-71bb-4c1f-973b-57c150717466` in
  that state. Revision `b9dc8b3` fixes this path; the removal retest above
  confirms the structured interrupted result and journal update on hardware.
  `removal.LQxIh9/import.json` is empty; the original error and database
  inspection are in the transcript, not a full database snapshot in the bundle.
- A rapid physical card replacement initially left UDisks media generation
  and mount ID unchanged. A later empty slot was recognized. That first import
  exceeded the test barrier's 1,800-second timeout (exit 1), so it is not a
  passed replacement test. See `swap-during-import.lfvCei/`. The separate
  `swap-retest.9A6G2c/` run used a 7,200-second barrier and a witnessed empty
  slot. It does not establish safe detection of the earlier rapid replacement.
- After an overnight laptop suspend, one eject unmounted the filesystem but
  its final UDisks lookup failed with “selected medium is unavailable”. It
  returned exit 3 and `ready=false`; subsequent discovery showed the same
  medium available and unmounted. See `eject-before-polkit.json` and
  `devices-after-eject-before-polkit.json`. Later regular eject succeeded.
  The operator reported mountpoint-cleanup journal messages, but the cause of
  the transient lookup failure and any causal role of suspend remain unknown.

The temporary Polkit rule was removed and its root-owned mount was regularly
unmounted. Acceptance archives and journals were retained. The dedicated
on-card mutation copy was retained at the initial evidence capture, then
became unavailable on the card following its approved repartitioning in the
continuation. At the end of the multi-partition test neither new filesystem
remained mounted.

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
