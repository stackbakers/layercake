# Design

## Context

The repository has a shell entrypoint using ExifTool and per-file rsync, incomplete sidecar handling, no Python package and no tests. The development container is Debian 13 with Python 3.13.5; the desktop target is Ubuntu 26.04.1. See proposal.md for motivation. This is the first change and has no implementation prerequisites.

## Goals / Non-Goals

**Goals:** A deterministic, inspectable plan shared by every later transport, with explicit coverage and original names.

**Non-Goals:** Writing media or import state, implementing transfer guarantees prematurely, installing desktop components, translating old CLI invocations.

## Decisions

### Package and command boundary

Use src/mdma, a pyproject.toml package with setuptools build backend, Python >=3.11, argparse and standard-library TOML/JSON/path handling. Keep modules for config, inventory, metadata, naming and plan models independent of future backends. Use pytest and ruff as development dependencies. Invoke ExifTool as an argument array with JSON output and no shell; use bounded batches and explicit timeouts. An extra Python EXIF wrapper is unnecessary for the initial read-only interface.

Archive the original mdma script byte-for-byte under legacy/mdma.sh, uninstalled. Replace its root entrypoint with a thin launcher for the package. Installed and repository entrypoints use the same parser. No import --photos/--videos aliases or legacy fallback. Until change 2 exists, a real import is explicitly unavailable.

Commands in this change: scan SOURCE --profile NAME and import SOURCE --profile NAME --dry-run, with --config and --json. Shared exit-code convention: 0 complete selected scope; 2 invalid configuration/prerequisite; 3 incomplete/error; 4 successful selected scope with unresolved/excluded coverage; 130 interrupted. Later commands reuse this convention.

### Configuration and stable plan models

Load $XDG_CONFIG_HOME/mdma/config.toml (fallback ~/.config/mdma/config.toml). Resolve explicit CLI > selected profile > global > default values; reject unknown keys and invalid types. Define one documented versioned configuration schema covering target variants local/ssh/nfs, time/naming policy, file rules, transfer limits and optional device automation. Reserved remote fields can be validated in plans, but unavailable backends remain explicitly unresolved.

ImportPlan v1 contains the effective configuration, source descriptor, inventory entries, ordered groups, planned target mappings and issues. An entry records original relative path, classification, size/stat snapshot, source hash when computed, metadata provenance, chosen time/offset certainty and group membership. JSON preserves raw POSIX paths using a base64 bytes field alongside escaped display text; never use lossy display strings for I/O. Job, transfer-state and progress models are added by change 2.

Source keys are stable hashes of a source descriptor: filesystem UUID when available, otherwise normalized source-root identity. Keys scope fallback paths, not content trust; copied UUIDs or replaced cards always require current inventories and hashes. Persist the descriptor in plans for later reconciliation.

### Inventory and sidecars

Inventory all entries without hidden-file shortcuts; distinguish ignored-by-rule, unknown, unsupported and unreadable. Use no-follow traversal and filesystem/mount boundary checks. Reject overlapping source/target roots and unsafe target ancestors. Missing target roots can be planned without creation; target-dependent guarantees remain pending.

Commit a versioned extension registry for ARW, DNG, NEF, CR2/CR3, RAF, RW2, ORF, PEF, SRW, JPG/JPEG, TIFF, PNG, HEIF/HEIC, AVIF, WEBP, GIF, BMP, MP4, MOV, M4V, MTS/M2TS, AVI and MKV. Recognize additional image/video types through ExifTool MIME/type results. Known extensions remain selected if parsing fails; unsupported files remain visible.

Group same-directory media sharing the exact original stem. Associate compound sidecars with their exact media filename and plain sidecars with the unique stem group. Include XMP, SRT, THM and known camera-specific XML/SCR rules; do not classify arbitrary XML as a camera sidecar. Implement documented Sony/DJI cross-directory patterns only with fixture-backed evidence. An unmatched known sidecar is independently selected under _sidecars/<source-key>/<original-relative-path>; an arbitrary unknown file remains unselected. Case-insensitive matching that yields multiple groups is ambiguous, never guessed.

### Time and naming

Default template is {taken:%Y/%m/%d}/{taken:%Y-%m-%dT%H-%M-%S}_{original_stem}.{ext}. The final extension is removed once to form original_stem; ext is lowercase. Keep original byte paths in the plan.

Photo priority: DateTimeOriginal with subsecond/offset tags, then CreateDate. Video priority: available explicit DateTimeOriginal/CreationDate, then MediaCreateDate, then CreateDate. Record the chosen tag, raw value and uncertainty. Never use FileModifyDate as implicit capture time. Preserve wall time and explicit offsets by default; an output timezone conversion requires configured source semantics. QuickTime UTC interpretation is an explicit device/profile setting. Reject impossible times; an unresolved conversion falls back to _undated with a warning rather than guessing DST folds or host timezone.

Choose a group's base time from the first valid RAW, then other still image, then video, with original byte-path sorting as the tie-breaker. Report conflicting group timestamps and use the recorded choice. Keep compound sidecar suffixes and group base names.

Permit only documented fields taken, original_stem, ext, source_key and sha256 and supported date-format tokens; no attribute lookup, evaluation or arbitrary Python formatting. Reject escaping paths and components exceeding target limits rather than silently truncating names.

For conflicting groups, derive a group SHA-256 from a canonical length-prefixed ordered sequence of original-relative-path bytes and full member hashes. Process groups in original-byte-path order; the first free base is unsuffixed, subsequent distinct groups use a 12-character group hash, extending through the full digest if needed. Compare full contents, not suffixes. Changes in observed target state may change allocation; a saved job later fixes the allocation. The backend must still handle publication races. A full-digest collision with different contents is an explicit error.

### Test inputs and development environment

Add ExifTool to the development Dockerfile and Python build/test dependencies to project configuration; do not require Docker inside the development container. Add Makefile targets without replacing existing container operations. Keep synthetic fixtures for missing dates, grouping, malformed metadata and unusual names; use small redistributable RAW/video fixtures or local private fixture paths for camera acceptance. Do not fabricate camera conformance from mocked ExifTool output.

## Risks / Trade-offs

- Camera metadata differs across models -> keep per-device overrides, provenance and fixture-backed rules.
- Dry-run hashing is expensive -> bounded streaming and visible phases; accuracy takes precedence.
- No real transfer in this first change -> explicit unsupported error, not a partial copy engine.
- Unsafe or unrepresentable path -> report the file and prevent complete coverage rather than rename it silently.

## Migration Plan

Introduce the new package and documented profile example, preserve the original script unchanged and leave archives untouched. Validate package installation and read-only planning on Python 3.11 and Ubuntu's Python. Rollback removes the new entrypoint/package; there is no data or journal migration because this change never writes import data.
