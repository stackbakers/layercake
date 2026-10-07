# Spec Delta

## Purpose

Make background media-import progress and safe-removal state visible in GNOME while keeping all transfer and integrity decisions in the import service.

## ADDED Requirements

### Requirement: Supported desktop integration

The extension SHALL provide a GNOME Shell 50 top-panel indicator on Ubuntu 26.04.1 Wayland and declare only tested shell versions supported.

#### Scenario: Supported session

- **WHEN** the extension is enabled in the supported GNOME session
- **THEN** the indicator displays the current service availability and jobs

### Requirement: Authoritative status presentation

The extension SHALL display source, target, phase, transferred/verified counters and unresolved issues from service snapshots. It SHALL never infer successful verification from bytes transferred or elapsed time.

#### Scenario: Transfer finished before verification

- **WHEN** all bytes are sent but the job is still verifying
- **THEN** the indicator shows verification in progress rather than success

#### Scenario: Unknown verification progress

- **WHEN** the service reports no byte total for the verification phase
- **THEN** the indicator presents an indeterminate phase

### Requirement: Service-only actions

Start, cancel, resume and eject actions SHALL invoke the documented service methods. The extension SHALL not access media paths, run shell commands, copy files or implement its own safety decisions.

#### Scenario: Cancel action

- **WHEN** the user cancels a running job
- **THEN** the extension sends Cancel and displays the acknowledged service state

#### Scenario: Unavailable eject

- **WHEN** the service reports active source access
- **THEN** the extension disables eject and explains the reason

### Requirement: Coverage and removal remain distinct

The extension SHALL separately present confirmed media, unknown or failed files and regular unmount status. It SHALL not advertise whole-card safety when coverage is incomplete.

#### Scenario: Successful import with unknown files

- **WHEN** media are saved but unknown source entries remain
- **THEN** the indicator shows the unresolved count without an unqualified all-data-saved message

#### Scenario: Busy medium

- **WHEN** verification succeeds but unmount fails
- **THEN** the indicator does not show safe-to-remove status

### Requirement: Lifecycle-safe reconnect

The extension SHALL recover authoritative state after service restart and release its signals, timers and UI objects when disabled. Disabling the extension SHALL not stop or duplicate imports.

#### Scenario: Disable during copying

- **WHEN** the user disables the extension while a job runs
- **THEN** the daemon continues the job and the extension releases its resources

#### Scenario: Service restart

- **WHEN** the service disappears and returns
- **THEN** the extension shows unavailable status during the gap and refreshes a full snapshot afterward

### Requirement: Visible errors without rendering executable data

The extension SHALL display errors and filenames as plain text, expose accessible control labels and remain responsive under frequent progress updates.

#### Scenario: Markup-like filename

- **WHEN** a filename contains markup or command text
- **THEN** the indicator displays it as text without interpreting it
