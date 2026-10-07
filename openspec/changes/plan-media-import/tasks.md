# Tasks

Implementation prerequisites: none. Read their implemented contracts before starting; planning status does not satisfy this prerequisite. All tasks below are implementation work, not completed by artifact creation.

## 1. Package and development baseline

- [ ] 1.1 Create the Python 3.11+ package, argparse entrypoint and build configuration; verify wheel installation and mdma --help in a clean venv.
- [ ] 1.2 Preserve the original shell script byte-for-byte as an uninstalled historical reference and replace the root launcher without aliases; verify byte equality and rejection of legacy import --photos/--videos forms.
- [ ] 1.3 Declare pytest, ruff and build tooling and add ExifTool to the development container configuration; verify the relevant Makefile checks, package build and ExifTool invocation without assuming nested Docker.

## 2. Configuration and inventory

- [ ] 2.1 Implement strict TOML profile parsing and precedence, including reserved target variants; verify invalid-key/type/template cases and CLI-over-profile resolution tests.
- [ ] 2.2 Implement versioned ImportPlan/source/entry models with lossless byte-path JSON fields; verify round trips for Unicode, undecodable bytes, newlines and multiple-dot filenames.
- [ ] 2.3 Implement no-follow inventory, mount boundaries, hidden entries, overlap rejection and issue accounting; verify unknown/excluded/unreadable entries and symlink/nested-mount tests.
- [ ] 2.4 Document profile schema, exit codes and read-only command behavior with examples; verify examples through CLI tests.

## 3. Metadata and naming

- [ ] 3.1 Implement bounded read-only ExifTool batches and media registry fallback; verify missing executable, malformed output, timeout and known-extension parsing failures.
- [ ] 3.2 Implement deterministic media grouping, plain/compound XMP rules and known camera-sidecar fallbacks; verify ambiguous cross-directory associations remain separately preserved.
- [ ] 3.3 Implement capture-time priorities, provenance and explicit timezone policies; verify missing dates, QuickTime uncertainty, DST ambiguity and identical plans under different host timezones.
- [ ] 3.4 Implement the original-stem template, safe expansion and deterministic full-hash-based collision allocation; verify the DSC01234.ARW example, path escapes, group suffixes and repeat planning.
- [ ] 3.5 Add fixture documentation and small lawful RAW/video/sidecar examples or explicit private-fixture loading; verify actual ExifTool outputs and record camera coverage without presenting mocks as camera acceptance.

## 4. Planning interface and integration

- [ ] 4.1 Expose scan and import --dry-run with human/JSON output and explicit unavailable real-import behavior; verify empty targets and journals remain unchanged.
- [ ] 4.2 Document fallback paths, supported sidecar rules and time overrides; verify the documented sample plan against fixtures.
- [ ] 4.3 Run the scoped test suite, ruff and package smoke checks on Python 3.11 and the Ubuntu target Python; record failures or unavailable environments explicitly.
