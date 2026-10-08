# mdma command line

```
mdma init-target TARGET [--json]
mdma doctor TARGET [--json]
mdma scan SOURCE --profile NAME [--config PATH] [--json] [--target ROOT] [--template T]
mdma import SOURCE --profile NAME [--dry-run] [--config PATH] [--json] [--target ROOT] [--template T]
mdma status JOB_ID [--json]
mdma resume JOB_ID [--json]
```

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
