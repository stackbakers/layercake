# media-import-planning Specification

## Purpose

Provide complete, read-only media inventories and deterministic destination plans that preserve original names and expose unresolved data before copying.

## Requirements

### Requirement: Read-only import planning

The system SHALL provide scan SOURCE --profile NAME and import SOURCE --profile NAME --dry-run without modifying source files, destination files or persistent import state. Plans SHALL identify unresolved target-dependent checks rather than report them as passed.

#### Scenario: Dry run against an uninitialized target

- **WHEN** a user plans an import into an uninitialized target
- **THEN** the plan reports the pending initialization and creates no directories, journal or receipts

#### Scenario: No unsupported real import

- **WHEN** a user requests a real import before the verified-imports capability is installed
- **THEN** the command fails explicitly without falling back to the legacy shell script

### Requirement: Validated configuration

The system SHALL load TOML profiles from the XDG configuration directory and resolve explicit CLI options over profile values, global values and defaults. Unknown keys, invalid types and invalid templates SHALL fail before import activity.

#### Scenario: Typo in a profile

- **WHEN** a profile contains an unknown configuration key
- **THEN** the command identifies that key and exits with a configuration error

#### Scenario: Configuration precedence

- **WHEN** a CLI option overrides a configured profile value
- **THEN** the reported effective plan contains the CLI value

### Requirement: Complete bounded inventory

The system SHALL recursively account for regular files, including hidden files, within the source filesystem. It SHALL report unknown, excluded, unreadable and unsupported entries, without following symlinks or crossing nested mounts. Overlapping source and target trees SHALL be rejected.

#### Scenario: Files outside DCIM

- **WHEN** recognized media or sidecars exist outside DCIM
- **THEN** they are inventoried alongside files in DCIM

#### Scenario: Symlink or nested mount

- **WHEN** an inventory entry is a symlink or another mounted filesystem
- **THEN** it is reported and not traversed

#### Scenario: Unreadable subtree

- **WHEN** a directory cannot be read
- **THEN** the inventory is marked incomplete and cannot claim whole-card coverage

### Requirement: Media classification despite metadata failure

The system SHALL recognize supported media through file-type metadata and a versioned extension registry including ARW, DNG, JPEG and common image/video formats. Missing or malformed metadata SHALL NOT silently exclude a file with a known media extension.

#### Scenario: Broken date metadata

- **WHEN** a recognized ARW cannot yield capture metadata
- **THEN** the ARW remains selected with a naming warning and undated destination

#### Scenario: Unrecognized file

- **WHEN** neither type detection nor configured rules identify a file
- **THEN** the file remains visible as unknown and is not silently selected or omitted

### Requirement: Sidecar association and preservation

The system SHALL associate sidecars only through unambiguous documented rules, preserve compound suffix conventions and keep grouped files related after renaming. Known sidecars with ambiguous or absent media associations SHALL be selected under _sidecars/<source-key>/<original-relative-path>.

#### Scenario: Compound and plain XMP names

- **WHEN** DSC0001.arw.xmp and DSC0001.xmp accompany DSC0001.arw
- **THEN** their planned names preserve the compound and plain suffix forms respectively

#### Scenario: Camera sidecar outside the media directory

- **WHEN** a known camera sidecar has no unique associated media file
- **THEN** it is selected under _sidecars and the unresolved association is reported

### Requirement: Original filename in the default template

The system SHALL default to {taken:%Y/%m/%d}/{taken:%Y-%m-%dT%H-%M-%S}_{original_stem}.{ext}. original_stem SHALL remove only the final extension, and ext SHALL be lowercase. Planned records SHALL retain the exact original relative path and full filename.

#### Scenario: Sony filename

- **WHEN** DSC01234.ARW has capture time 2026-10-07 14:23:51
- **THEN** its planned relative path is 2026/10/07/2026-10-07T14-23-51_DSC01234.arw

#### Scenario: Multiple dots

- **WHEN** a file is named shoot.v2.DNG
- **THEN** original_stem is shoot.v2 and ext is dng

### Requirement: Explicit capture-time semantics

The system SHALL prefer original capture metadata over filesystem times, preserve camera wall time when no timezone is present and never infer a timezone from the import host. Profiles SHALL support explicit metadata priorities and timezone policies; ambiguous or invalid conversions SHALL be reported.

#### Scenario: Different host timezone

- **WHEN** the same timezone-less file is planned on hosts with different timezones
- **THEN** both plans use the same capture date and wall time

#### Scenario: QuickTime values without reliable offset

- **WHEN** a video timestamp has no reliable timezone and no device override exists
- **THEN** the value is preserved as camera wall time and its timezone uncertainty is recorded

### Requirement: Undated media remain importable

The system SHALL place media without a usable capture time under _undated/<source-key>/<original-relative-path> and report the reason. It SHALL NOT invent a date or silently substitute file modification time.

#### Scenario: Missing timestamp

- **WHEN** a selected DNG has no usable configured capture-time field
- **THEN** it remains selected under _undated with its original relative path

### Requirement: Deterministic no-overwrite name resolution

The system SHALL resolve distinct-content name collisions deterministically using a SHA-256-derived suffix starting at twelve hexadecimal characters and extending if necessary. Group members SHALL share the resolved base. A shortened hash SHALL never establish content equality.

#### Scenario: Two distinct captures in the same second

- **WHEN** different-content groups produce the same destination names
- **THEN** the plan assigns stable distinct group names without discarding a member

#### Scenario: Repeated planning

- **WHEN** the same inputs, effective configuration and observed target state are planned twice
- **THEN** the resulting group names and mappings are identical

### Requirement: Safe template expansion

The system SHALL treat filenames and metadata as data, reject executable template expressions and prevent absolute-path, parent-directory and symlink escapes from the target root. Unsupported path representations SHALL be explicit errors, not lossy substitutions.

#### Scenario: Traversal from a template

- **WHEN** a template produces a parent-directory component outside the target root
- **THEN** planning fails before creating destination content

#### Scenario: Unusual filename

- **WHEN** a supported filename includes spaces, newlines, quotes or shell metacharacters
- **THEN** the name is represented losslessly and never executed

### Requirement: Machine-readable plan contract

The system SHALL provide versioned JSON plans containing effective configuration, source identity, original paths, classification, groups, chosen times, destination mappings and all inventory issues. Human output SHALL distinguish selected-media coverage from whole-card coverage.

#### Scenario: Unknown file beside valid media

- **WHEN** all recognized media are plannable but another file is unknown
- **THEN** the result lists that file and does not claim the entire card is covered

### Requirement: No compatibility aliases

The new CLI SHALL reject legacy import argument forms rather than translate them or invoke the old implementation. Historical shell code SHALL NOT be installed as a fallback entrypoint.

#### Scenario: Legacy invocation

- **WHEN** the user invokes import --photos SOURCE TARGET
- **THEN** the new CLI reports usage for the supported profile-based syntax
