# mdma command line

```
mdma init-target TARGET [--json]
mdma init-target --profile NAME [--config PATH] [--json]
mdma doctor TARGET [--json]
mdma doctor --profile NAME [--config PATH] [--json]
mdma scan SOURCE --profile NAME [--config PATH] [--json] [--target ROOT] [--template T]
mdma import SOURCE --profile NAME [--dry-run] [--config PATH] [--json] [--target ROOT] [--template T]
mdma status JOB_ID [--json]
mdma resume JOB_ID [--json]
mdma index-target --profile NAME [--config PATH] [--json] [--target ROOT]
mdma verify JOB_ID [--profile NAME] [--recover-state] [--json]
mdma eligible SOURCE --profile NAME [--config PATH] [--json] [--target ROOT]
```

`init-target` and `doctor` accept either a local target directory or a
profile (`--profile NAME --config PATH`) whose target `kind` is `local`,
`ssh` or `nfs`, so a remote or mounted target is initialized and diagnosed
through the same trusted entry points. Exactly one of the two forms is
required.

## Local target requirements

`init-target` explicitly initializes an existing absolute local directory.
The root and its path components must not be symlinks. Local targets on
network-mounted filesystems are rejected with
`network-mounted target filesystem '<type>' is not supported`; this includes
NFS, CIFS/SMB and SSHFS. Typical preflight errors include
`target root must be an absolute path`,
`target path contains a symlink component` and `target root is not a directory`.
Initialization exercises exclusive file creation,
hardlink publication, file `fsync` and directory `fsync` using uniquely
named probe files that it owns. If a required operation fails, initialization
fails explicitly and does not record a successful capability result.
The capability gate reports `target lacks required durability capabilities:`
followed by any missing hardlink or synchronization operation; operating
system errors from an actual probe are reported as `target error: <error>`.

Successful initialization writes `.mdma/target.json` with a stable target
UUID and creates private staging and receipt directories. Re-running
`init-target` preserves that UUID. `doctor` only reads the target identity
and filesystem information; it does not create probes, initialize a target
or change target files. Write-capability values shown by `doctor` are the
historical results recorded at initialization, not a fresh durability test.

The local backend depends on a trusted archive root and storage stack. It
prevents accidental path replacement and verifies bytes after publication,
but does not protect against a hostile process replacing ancestor directories,
storage hardware or a filesystem server that falsely acknowledges `fsync`,
or volatile caches that return data not yet on physical media. A successful
readback is evidence of matching bytes, not proof of physical-media survival.
Concurrent imports of the same canonical source are excluded with a local
advisory claim under `$XDG_RUNTIME_DIR/mdma/source-claims` (or the
user-private `/tmp/mdma-<uid>/mdma/source-claims` fallback). If another
process holds it, mdma reports `source is already claimed by another mdma
process: <source>`.

## SSH target requirements

An SSH target is a regular Linux shell account on a trusted server, reached
through the local OpenSSH client. The profile names the target with
`kind = "ssh"`, `host`, `user`, `port` and an absolute `root` on the server:

```toml
[profiles.remote.target]
kind = "ssh"
host = "archive-host"
user = "archive"
port = 22
root = "/srv/archive"
```

`host` is treated as an SSH destination (normally a host alias), so host
aliases, `~/.ssh/config`, `known_hosts`, `ProxyJump` and the SSH agent keep
working. Each SSH operation opens a fresh connection with `ControlMaster=no`
and `ControlPath=none`, so an existing multiplexed connection cannot bypass
the configured host-key and credential checks.
mdma passes `StrictHostKeyChecking=yes` and `BatchMode=yes` and never
accepts an unknown host key or prompts for a password: credentials must come
from the agent, key files or the user's SSH configuration, and a missing key
fails visibly with the underlying SSH message instead of hanging. Values that
could become SSH options (leading `-`, whitespace, control characters) are
rejected before any connection.

No helper, daemon, Python, rsync or mdma installation is required on the
server. mdma uses the server's ordinary shell and these mandatory utilities,
queried by capability probes rather than trusted from a version label:

| Utility | Required operation |
| --- | --- |
| `cat` | byte streaming into staging |
| `stat` | file inspection (mode, size, identity, nanosecond times) |
| `sha256sum` | complete remote content hashing |
| `sync` | persistence with file and directory operands |
| `mkdir`, `ln -T`, `rm` (with `-d`) | directory creation, no-replace publication, owned staging cleanup |
| `test`, `printf` | entry validation and protocol responses |
| `find` (GNU, `-printf` with NUL output) | directory enumeration |

A missing utility rejects the target during initialization with a message that
names each missing operation, for example
`remote server lacks required utilities; mdma installs no helper automatically.
missing: sha256sum (hashing), find (directory enumeration)`. mdma never
installs a helper or falls back to a weaker check. `doctor` performs only
read-only probes and never writes to the server; `init-target` creates the
private `.mdma` directories and runs owned write probes (exclusive creation,
hardlink identity, file and directory `sync`) before recording the target
identity.

SSH imports and audits satisfy the same verified-import and archive-audit
contracts as local ones. Remote writes are closed and synchronized, then the
complete server-side bytes are read back and hashed; a local send-stream
digest or a zero SSH exit status alone is never target verification. Shell
arguments are transported as quoted data, so quotes, newlines, leading dashes,
byte paths and command-substitution text stay literal, and unexpected startup
output invalidates a response instead of counting as success. Publication
uses a no-replace hardlink; an existing different file is preserved and
reported as a collision.

Each attempt uses a unique staging path and completion markers are only
recorded after the writer process has been observed to exit. If the
connection is lost after a write, publication or receipt, the result is
reported as indeterminate and never as success; the affected attempt is
retained rather than reused, and recovery checks the final file or receipt
before retrying instead of blindly replacing or duplicating data. Cleanup
only removes attempts this process owns and whose writer result is proven, so
a possibly still-running remote writer keeps its staging. The SSH backend
trusts the server account and the target directory owners: it protects against
accidental replacement and concurrent file creators, not against a hostile
server or a client mounting the same archive a second time.

## NFS target requirements

An NFS profile names one archive through two independent routes: a client
mount and an SSH-accessible server path. `root` is the absolute client mount
path, `export` is the expected NFS export, `host`/`user`/`port` name the SSH
route to the same server, `server_root` is the absolute server-side root, and
an optional `relative_root` selects a subdirectory below both.

```toml
[profiles.archive-nfs.target]
kind = "nfs"
root = "/mnt/archive"
export = "nfs-server:/srv/archive"
host = "archive-host"
server_root = "/srv/archive"
```

mdma never treats a pathname that merely exists locally as an export. It
parses `/proc/self/mountinfo` with its backslash-escape conventions and
requires the configured path to sit on an `nfs`/`nfs4` filesystem whose source
matches `export` exactly. Mounts using `soft` or `softerr` are rejected as
unsupported before any media is transferred; mdma never changes mount or
server configuration to make a mount acceptable.

`init-target` opens the mount through pinned directory descriptors and runs a
two-way challenge before recording the persistent target UUID: it writes a
random nonce through the mount and reads it back through SSH, then writes a
nonce through SSH and reads it back through the mount. A configured NFS path
that does not address the same archive as `server_root` therefore fails to
initialize instead of creating a new identity. Only probes this run owns are
cleaned up. `doctor` performs the same capability checks and re-reads the
recorded identity through both routes read-only, without writing: it fails
when the two routes show different target identities.

Each real import and resume repeats a fresh staging challenge over both routes
and re-validates the mount identity (mount ID, device, source, filesystem
type) before confirmed operations. This challenge is part of mutating
preflight and never runs for `doctor`, `scan` or `import --dry-run`. If the
mount is absent or replaced, or its identity changes during a run, affected
operations are not confirmed and require reconciliation; mdma never reopens a
missing mountpoint as a plain local directory and never writes below an
unmounted mountpoint. The mount binding is re-checked before server-side
synchronization, hashing, publication and receipt creation, so a mount that is
replaced mid-run stops the confirmation instead of letting the SSH-side commit
succeed. Every relative open and the mount open also verify the opened
descriptor's kernel mount identity (its mount ID) against the pinned mount, so
a nested or bind mount below the archive (for example one mounted over
`.mdma/staging`) is rejected even when it shares the filesystem device,
instead of receiving writes that belong to the bound archive. Because mdma
never resolves the NFS path in the controller (resolving would `lstat` the NFS
path and could block on a hard mount), the mount path must name the real mount
point rather than a symlink to it. Mount IDs are unique only until the kernel
reuses them, so mdma never ranks stacked mounts by identifier or list order:
a path covered by more than one mount is refused as ambiguous, naming every
mount ID, and so is a path whose **ancestor** mount point is covered by more
than one mount — an over-mounted parent hides the bound archive below it while
its own entry keeps an unchanged identity. The same applies when a filesystem
is mounted for the first time on a previously unmounted parent directory: that
mount's ID is outside the bound mount's parent chain, so the archive below it
is no longer visible on the client and the binding is refused. The refusal
applies whether the path is already covered at `init-target` or is mounted
over during a run.

Media bytes are written and closed through the NFS mount, then synchronized,
fully hashed and published without replacement through the authoritative SSH
route, followed by server-side receipt publication. A client read that
matches the source never replaces the server-side comparison: if the server
bytes differ, verification fails and the source stays unconfirmed. When SSH
is unavailable, no verification-only route based on a stale client cache
exists, so no confirmed result or eligibility is granted. The NFS backend
shares the same target UUID as an SSH profile that addresses the same server
root, so one archive reached through both routes is not counted as two
independent target copies.

Every potentially blocking NFS operation — opening the mount, opening relative
paths, reading, writing and file or directory `fsync` — runs in supervised
worker processes that inherit the pinned mount descriptors and the source
claim; the controller itself issues no NFS syscall, so a hard-mount outage
cannot stall it without reporting `cancellation pending`. A cancellation
request or worker timeout is not a confirmed termination: while a worker may
still hold its handles, the interface stays responsive, the cancellation
remains pending, source ownership is retained and no force-unmount or
kill-success is invented. The read-only `eligible` audit behaves the same way:
it keeps the source claim instead of releasing it while a worker may still
hold the medium. Recovery inspects server state through SSH before retrying an
ambiguous attempt and never reuses or removes staging a worker might still be
writing.

Real NFS acceptance requires a Linux host or VM with a controlled export and
the privileges to mount it: root or `CAP_SYS_ADMIN` plus the client and server
tooling (`mount.nfs`/`mount.nfs4`, `exportfs` from `nfs-kernel-server` and the
NFS kernel module). An unprivileged development container cannot mount NFS,
and the integration fixture reports the missing privileges and tooling and
skips rather than substituting a mock for kernel acceptance. The dedicated
environment uses a disposable loopback export and never reconfigures a
production export; a partially applied setup is rolled back completely so a
failed mount leaves no export entry behind.

## Copy and verification phases

The verified-copy protocol treats copying and verification as separate
phases; transfer completion alone is not success:

1. mdma hashes the complete source and captures its device, inode, mode, size,
   modification time and change time.
2. It copies with a bounded 8 MiB default buffer into an exclusive
   `.mdma/staging/<job-uuid>/<attempt-uuid>/data` file while hashing the
   source stream again. A content or observed-attribute change aborts the
   attempt.
3. It applies the destination mode and source modification time, flushes the
   staged file and every relevant ancestor directory, then fully hashes the
   staged bytes.
4. It publishes using a no-replace hardlink and synchronizes the destination
   directory chain. Existing names are preserved; a collision is resolved by
   the caller or returned as an explicit error.
5. It reopens and fully hashes the published path. A `VerifiedCopy` result is
   returned only if source, staged content and final content agree and all
   required synchronization succeeds.

The final filename can become visible between publication and the successful
directory synchronization/readback. If an error occurs at that boundary,
the file may remain visible but is **not confirmed**. Do not delete or reuse
it based on its name or stat values; recovery must freshly hash it and
reconcile its evidence. The same rule applies to a failure after any file or
directory `fsync`. An existing duplicate is skipped only after a fresh full
source hash, target-file and ancestor synchronization, a complete target
hash, and a final source-stability check; indexes and size/mtime tuples do
not qualify it.

For example, the backend integration test copies a selected source to
`archive/2026/media.bin` through an attempt-owned staging path, then verifies
the final bytes, size, preserved modification time and configured mode. The
same flow leaves a pre-existing destination byte-for-byte unchanged and
rejects same-size corruption even when its modification time is restored.
`scan` and `import --dry-run` are read-only: they never modify source files,
destination files or persistent import state. Planning into an uninitialized
target reports the pending initialization and creates no directories,
journal or receipts. A real import requires an initialized local target; the
historical shell script under `legacy/` is never invoked as a fallback.

## Journal, job states and recovery

The local SQLite journal defaults to
`$XDG_STATE_HOME/mdma/state.sqlite3` or
`~/.local/state/mdma/state.sqlite3`. The journal is local-only and is not
stored inside the source or target. `import` prints or returns a job UUID;
use it with `status` or `resume`:

```text
mdma import SOURCE --profile NAME --json
mdma status JOB_ID --json
mdma resume JOB_ID --json
```

A new job is journaled as `planned` with its plan and selected members before
copying. Resume changes it to `running`. Each selected member moves through
`pending`, `transferring`, and `verified`; a group becomes `confirmed` only
after all members are freshly verified, a target receipt is synchronized and
read back, and the local journal transaction commits. A transfer or receipt
failure leaves that member or group unconfirmed. The final job is `completed`
only when every selected member and group is confirmed, the inventory has not
changed, and owned staging cleanup completed; otherwise it remains
`incomplete`.

`resume` uses the saved plan, freshly inventories the source, re-hashes source
and destination bytes, reconciles any durable target receipt, and restarts
partial transfers with new staging attempts. A newly selected source file or
a missing planned file keeps that job incomplete; make a new plan/import to
include newly added files. A source inventory change detected during the
final reconciliation (`source inventory changed while the import was
running`) likewise keeps the job incomplete. Only classified transient
resource errors (`EINTR`, `EAGAIN`, `EBUSY`, `ETIMEDOUT`, and `ESTALE` where
available) receive at most three automatic retries, with delays of 2, 5 and
15 seconds. Integrity mismatches are never automatically retried and remain
visible in the incomplete result. Retries never overwrite an occupied
destination, trust only cached stat values, or remove unknown, active,
symlinked or non-regular staging content. This is the same recovery behavior
exercised by the fixtures that restart after publication, after receipt
creation, before and after the local journal commit, and during a partial
transfer.

If a different regular file appears at a planned destination after planning,
resume allocates a deterministic suffix for the full media group, saves the
updated source-to-destination mapping in the job plan before copying, and
leaves the pre-existing target bytes untouched. If no safe suffix can be
allocated, that group remains incomplete while independent groups continue.

Transfers run synchronously in the CLI. On interruption, the active operation
unwinds before the command exits, its staging ownership lock and source claim
are released, and any partial attempt is left for safe reconciliation on
resume; no background transfer worker is abandoned.

`status` is deliberately historical: it reports journal state and the last
successful verification timestamp without reading source or target media.
It may therefore report `completed` even if files were changed or removed
after that verification. Run `resume` to revalidate bytes and reconcile the
job; the reported status is not a fresh integrity check.

For JSON imports and resumes, the result contains ordered version-1
`mdma.progress-event` records with monotonically increasing sequence numbers,
phase, file counters, byte counters (unknown total sizes are `null`), issues
and outcome. The final object is `mdma.import-result`; `status` returns
`mdma.job-status`.

Legacy argument forms such as `import --photos SOURCE TARGET` are rejected
with the supported profile-based usage (exit 2); they are not translated.

## Archive indexing, audits and eligibility

### index-target: candidates, never evidence

`index-target` enumerates an initialized archive through the same backend as
imports, skips the internal `.mdma` namespace and completely hashes every
regular media and known sidecar candidate with a streaming SHA-256. It never
renames, modifies or deletes archive content: legacy filenames and bytes stay
exactly as they are, and the command writes nothing inside the target. Entries
that are not media or sidecar candidates are reported as `unsupported`,
unreadable entries as `unreadable`, and files that change while being hashed
as `unstable` — unstable entries are never stored as trusted matches. The
result updates only the local target-scoped content index (key: target UUID,
full hash and byte size, with every matching path retained); it never creates
capture receipts by itself.

Index content is a candidate list only. During a real import, a candidate is
used only after the same fresh verification as any other duplicate: complete
source hash, target and ancestor synchronization, complete target hash and a
final source-stability check. A stale candidate — for example archive bytes
that were corrupted after indexing while size and modification time were
preserved — fails that comparison and the importer falls back to copying to
its planned destination. When a candidate does verify, the import *adopts* the
existing archive file under its current name instead of imposing the newly
planned name, records the adopted path in the job plan and confirms the group
through the normal target receipt protocol. Preserving existing archive names
takes precedence over renaming adopted media.

### verify JOB: fresh current audit

`verify JOB` reads every complete current destination file of a job on the
target, synchronizes it like a live duplicate check and compares the full hash
and size against the recorded evidence. It validates the configured target
identity first: a path that now refers to a different target UUID is rejected
instead of approving similarly named files. Each file receives a current
observation — `verified`, `missing`, `unreadable`, `replaced` (different size
or no longer a regular file) or `corrupted` (same size, different bytes) —
together with the observed hash and `checked_at`. Observations are stored in
the local journal; immutable historical receipts are never rewritten by an
audit, and a failed observation overrides the earlier success in later views.

With `--recover-state`, verify can rebuild local mappings from supported,
well-formed target receipts when local state was lost. Receipts are validated
completely before use: schema and version, canonical job and target UUIDs,
target identity match, root-relative normalized destination paths confined to
the archive (never inside `.mdma`), member completeness and expected value
types. Unsupported versions and malformed receipts are reported and never
silently trusted or executed. An explicit `--recover-state` re-validates the
target receipts on every call, so a damaged receipt does not become invisible
just because the job already exists locally again. A partially successful
recovery is never
reported as unrestricted success: rejected receipts appear as
`recover_rejections` with `current: false` (exit 3), because evidence that
could not be recovered was never observed, and the shared recovery path
persistently marks every affected job with status `recovered-incomplete` —
whether the recovery was the explicit `--recover-state` or the automatic one
performed by `eligible` — so later runs keep reporting it. Open rejections
are durably recorded in the local journal and lifted only when the same
receipt parses successfully again and its mappings are confirmed present in
local state — imported by that scan or already recorded. A receipt that
merely parses while a source-key filter skips importing it keeps the
rejection open, and removing a damaged receipt keeps the job restricted with
`current: false`; only a restoration that actually recovers the mappings
clears the marker. Recovered records stay
historical
candidates: they require fresh verification like any other evidence.
Recovered configuration is historical data — it is never executed and its
recorded target never redirects or reselects the audited target; the audit
always reads the configured target.

### eligible SOURCE: time-bound observation, never deletion

`eligible SOURCE --profile NAME` inventories the current source under the
shared source claim, hashes every selected group member completely, and looks
for durable import receipts that cover the current group. Before any group is
approved, every member is re-read and the group membership is re-derived: a
source or grouping change during the audit invalidates the whole group
instead of approving stale evidence. A receipt only
covers a group when it records exactly the current group members (path and
content): a changed source path, a reused card path with different content, an
additional or detached sidecar all require a new import instead of inheriting
the old receipt. Every candidate destination is then freshly synchronized and
hashed against the current source bytes; a replaced, byte-identical target
that fails current synchronization is not eligible. The result distinguishes
`eligible` entries (with target path, full hash, evidence job and check time),
`ineligible` entries with reasons, and `unresolved` coverage (unknown,
unsupported, excluded or unreadable source entries) separately. Receipts
rejected during automatic recovery are listed as `recover_rejections` and
prevent an unrestricted whole-card claim. Per-file
eligibility never implies that formatting the whole card is safe:
`whole_card_covered` is claimed only when every selected member is eligible,
the final source inventory taken at the end of the audit matches the audited
selection, no unresolved coverage remains and no receipt was rejected
(`inventory_changed_during_audit` reports a change such as a file appearing
mid-audit).

Eligibility is an observation at `checked_at`, not a lock on the future:
later archive or source edits can invalidate it at any time, and mdma neither
deletes files nor offers a deletion command. An index entry or an old receipt
alone never authorizes eligibility — only a durable receipt paired with fresh
verification does. Exit codes: 0 when everything selected is eligible with no
unresolved coverage, 3 when any selected file is ineligible, 4 when selected
media are eligible but unresolved coverage remains, 2 for configuration or
target errors.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | complete selected scope, nothing unresolved |
| 2 | invalid configuration or missing prerequisite (bad profile, unsafe target overlap, uninitialized target) |
| 3 | incomplete import or inventory errors (source changed, unreadable subtree, destination symlink, failed verification) |
| 4 | completed selected scope with unresolved or excluded coverage (unknown files, sidecar fallbacks, pending target checks) |
| 130 | interrupted |

## Coverage

Human output reports two different claims:

- *selected-media coverage*: every recognized media file and sidecar has a
  planned destination (or an explicit error).
- *whole-card coverage*: only claimed when the inventory is complete and no
  unknown, unsupported, excluded, unreadable, symlink or mount-boundary
  entries remain. A single unknown file beside valid media therefore never
  lets mdma claim the entire card is covered.

## Fallback paths

Files that cannot follow the template still get deterministic destinations:

- `_undated/<source-key>/<original-relative-path>` — selected media without a
  usable capture time. mdma never invents a date and never substitutes the
  file modification time; the reason is reported.
- `_sidecars/<source-key>/<original-relative-path>` — known sidecars whose
  media association is ambiguous or absent. The unresolved association is
  reported.

`<source-key>` is a stable hash of the source identity: the filesystem UUID
when available, otherwise the normalized source root path.

Destination conflicts are resolved for every selected file, not only for
template-planned media: when a fallback path or a sidecar destination is
already occupied by different content, a directory, a symlink or an
unverifiable entry, a deterministic suffix derived from the source path is
inserted before the final extension (12 hexadecimal characters, extended
through the full SHA-256 digest if necessary). Directories and unreadable
entries are never treated as free destinations. Media and their sidecars
always share one resolved name: dated groups suffix the group body, undated
groups suffix all members and sidecars with the same group suffix, so the
`IMG.ARW` / `IMG.ARW.xmp` relationship survives a conflict. The same holds
when two selected files collide only *within* the plan: the group is
re-allocated as a whole, and a compound sidecar always inherits the suffix
of its own media file. Never does a suffix land inside an extension
(`X.arw.xmp` becomes `X_<suffix>.arw.xmp`), and hidden names keep their
meaning (`.IMG.ARW` / `.IMG.xmp` stay `.IMG.ARW` / `.IMG.xmp`). Every final
destination — including suffix and sidecar forms — is validated against
path limits and symlink components; oversized components and escaping
symlinks are explicit errors.

## Sidecar rules

- Media files in one directory sharing the *exact* original stem form one
  group; stems that differ only by case stay in separate groups.
- Compound sidecars (`DSC0001.arw.xmp`) attach to the exact media filename
  in the same directory and keep the compound suffix form of their
  associated media file after renaming (`IMG.JPG.xmp` stays
  `<body>.jpg.xmp` even when the group also contains an ARW).
- Plain sidecars (`DSC0001.xmp`, `DSC0001.srt`, `DSC0001.thm`, `DSC0001.scr`)
  attach to the unique stem group in the *same* directory (matched
  case-insensitively) and keep the plain suffix form.
- Case-insensitive matching that yields multiple candidate groups — or a
  compound match onto multiple case-variant media files — is ambiguous and
  is never guessed: the sidecar goes to `_sidecars/...` and the ambiguity is
  reported.
- Cross-directory sidecar patterns (for example Sony `MISC/THM` or SCR files)
  are recognized as known sidecar types; without an in-directory match they
  are kept under `_sidecars/...` with an unresolved association. Camera
  cross-directory reassociation is added only with fixture-backed evidence.
- Arbitrary `.xml` files are unknown files, not sidecars.

## Time overrides

Device overrides apply when metadata yields no capture time:

```toml
[[profiles.home.time.overrides]]
match = 'DJI_0001\.MP4'
taken = "2026-08-01 10:00:00"
offset = "+02:00"
```

The chosen tag, raw value and any uncertainty are recorded in every plan
(`tag: override` for device overrides). QuickTime times without a reliable
offset stay camera wall time with `uncertainty: quicktime-offset-unknown`
unless `quicktime_utc = true`.

## Sample plan

With the sample tree from `fixtures/sample-plan/` (see `fixtures/README.md`),
a profile targeting an existing empty directory and the time override from
`fixtures/sample-plan/config.toml`, `mdma scan sample --profile sample
--config fixtures/sample-plan/config.toml --json` plans:

| Source | Destination |
| --- | --- |
| `DCIM/100MSDCF/DSC01234.ARW` | `2026/10/07/2026-10-07T14-23-51_DSC01234.arw` |
| `DCIM/100MSDCF/DSC01234.JPG` | `2026/10/07/2026-10-07T14-23-51_DSC01234.jpg` |
| `DCIM/100MSDCF/DSC01234.ARW.xmp` | `2026/10/07/2026-10-07T14-23-51_DSC01234.arw.xmp` |
| `MISC/THM/DSC01234.SRT` | `_sidecars/<source-key>/MISC/THM/DSC01234.SRT` |
| `README.TXT` | not selected; inventoried as unknown |

`tests/test_docs_sample.py` verifies this documented sample against the
fixture tree. The command exits 4 (unresolved coverage: unknown file,
sidecar fallback, and without ExifTool a metadata warning); it exits 0 in
nothing to resolve situations only.

## JSON plans

`--json` emits the versioned plan (`schema: mdma.import-plan`, `version: 1`)
containing the effective configuration, source descriptor, inventory entries,
ordered groups, chosen times with provenance, destination mappings and all
inventory issues. Raw paths are stored losslessly as base64 bytes next to an
escaped display form; display forms are never used for I/O.

## Removable media (optional desktop integration)

Explicit path imports need only the core Python package. Device commands also
need the distribution packages `python3-gi`, `gir1.2-glib-2.0` and `udisks2`, a
system bus and the desktop's normal Polkit authorization. Install those packages
through your system administrator, then use the distribution Python or
`make bootstrap-desktop` (a separate venv with system site packages).

```sh
mdma devices --json
mdma scan --device /org/freedesktop/UDisks2/block_devices/sdb1 --profile camera
mdma import --device /org/freedesktop/UDisks2/block_devices/sdb1 --profile camera
```

Copy `object_path` from the current `devices` output; the example path is not a
persistent card identifier. A drive object path also works when exactly one
eligible filesystem is present. Multiple filesystems require an explicit block
object path. `SOURCE` and `--device` are mutually exclusive.

The report separates the reader object and serial, the block object and device
major/minor number, the observed media generation, filesystem UUID/label, mount
points and kernel mount IDs. A reused reader, device node, label or copied UUID
is never proof of identical content. Refresh discovery after card changes;
imports still inventory and verify complete source bytes. USB mass storage
remains visible even when it reports `Removable=false`.

### Mount ownership and stability

For an unmounted source, mdma requests UDisks `Filesystem.Mount` with
`options=ro` and checks the returned mount is read-only. Denial, unsupported
options or a writable result fail explicitly; mdma never retries writable.
Existing mounts, including writable mounts created by the desktop or user,
are reused without remounting. For example, an initially unmounted `sdb1`
records `mount_created_by_mdma=true`; the same filesystem mounted by your file
manager records `false`. These observations are saved under
`source.removable_observation` in the JSON plan and immutable job plan.
Mounts are left in place after scan/import; use explicit `eject` to unmount.

Before source opens and group confirmation, device imports re-resolve the
current medium and mount observation. Resume uses that saved observation;
removal or generation/mount replacement interrupts the job, clears its local
confirmation and requires a new plan. Existing receipts remain historical
byte evidence. Source files are still fully hashed and checked for mutation:
a pre-existing writable mount permits other programs to write, and hardware
that cannot report media changes limits the observation. Identifiers and
read-only requests do not replace byte verification.

Source claims serialize all mdma readers of one filesystem, including source
subdirectories, symlinks and bind aliases. This deliberately also serializes
independent directory trees on the same filesystem. Claims are private to the
current user and remain advisory with respect to other programs. Forked source
workers inherit the kernel lock; supervisor death does not release it while a
worker survives. A worker in blocked I/O must actually exit before eject can
proceed. Do not remove lock files to override a busy source.

### Regular eject and coverage

```sh
mdma eject /org/freedesktop/UDisks2/block_devices/sdb1 --json
```

Eject accepts a filesystem or drive object path and considers every filesystem
on that medium, including ignored partitions. It first acquires all source
claims, then requests ordinary UDisks `Filesystem.Unmount` for each mounted
filesystem and refreshes discovery. It reports per-filesystem errors and a
separate `removal.ready` boolean. Busy, denied, partially completed or
media-changed operations return exit code 3. It never uses force/lazy flags,
`Drive.Eject` or `Drive.PowerOff`; another slot of a shared reader stays in use.

`backup_coverage` and `removal` are independent JSON fields. Import reports
historical verified selected-media and whole-card coverage, with removal
`not_requested`. Eject reports coverage `not_checked`, including unknown files
`not_checked`; unmounting does not audit bytes or imply any backup. For example,
an import can confirm selected photos with `whole_card_covered=false` because
unknown files remain, then eject can report `removal.ready=true`. Conversely,
valid backup evidence is preserved when an unrelated program makes unmount
fail. Use `eligible SOURCE --profile NAME` before eject for a fresh per-file
source/target audit; it explicitly reports unresolved files and whole-card
coverage. A successful eject alone never authorizes deletion.
