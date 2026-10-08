# mdma command line

```
mdma scan SOURCE --profile NAME [--config PATH] [--json] [--target ROOT] [--template T]
mdma import SOURCE --profile NAME --dry-run [--config PATH] [--json] [--target ROOT] [--template T]
```

`scan` and `import --dry-run` are read-only: they never modify source files,
destination files or persistent import state. Planning into an uninitialized
target reports the pending initialization and creates no directories,
journal or receipts. A real import fails explicitly (exit 2) until the
verified-imports capability is installed; the historical shell script under
`legacy/` is never invoked as a fallback.

Legacy argument forms such as `import --photos SOURCE TARGET` are rejected
with the supported profile-based usage (exit 2); they are not translated.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | complete selected scope, nothing unresolved |
| 2 | invalid configuration or missing prerequisite (bad profile, unsafe target overlap, real import without backend) |
| 3 | incomplete inventory or errors (unreadable subtree, destination symlink) |
| 4 | successful selected scope with unresolved or excluded coverage (unknown files, sidecar fallbacks, pending target checks) |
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
