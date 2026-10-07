# Spec Delta

## Purpose

Identify removable sources and manage their mount lifecycle without confusing completed imports, card changes or pending accesses with safe physical removal.

## ADDED Requirements

### Requirement: Distinct device and medium identity

The system SHALL expose devices with reader, current medium and mount information. It SHALL not treat a device node, label, reader serial or filesystem UUID alone as proof that the same source content is present.

#### Scenario: Card replacement in one reader

- **WHEN** a different card is inserted into the same USB reader
- **THEN** the system refreshes source identity and inventory rather than resuming by reader identity alone

#### Scenario: USB device reports nonremovable

- **WHEN** a configured USB mass-storage device reports a false removable flag
- **THEN** the device remains discoverable and its explicit configuration can select it

### Requirement: Non-destructive mounting

The system SHALL request read-only mounts for unmounted sources it mounts itself, preserve existing mount options and report denied or unsupported mount operations. It SHALL never silently retry a failed read-only mount as writable.

#### Scenario: Already mounted writable

- **WHEN** the user has already mounted a card writable
- **THEN** mdma preserves that mount and applies source-stability checks without writing the card

#### Scenario: Read-only mount denied

- **WHEN** the required mount operation is denied
- **THEN** mdma reports the failure and does not bypass access controls

### Requirement: Exclusive source ownership

The system SHALL prevent simultaneous mdma import jobs from reading the same claimed source through different paths or CLI/service entrypoints. Source claims SHALL remain held until all owning workers have stopped accessing it.

#### Scenario: Two entrypoints

- **WHEN** a CLI job and a service job request the same medium
- **THEN** only one receives the source claim

#### Scenario: Blocked worker

- **WHEN** a cancelled worker still owns open source handles
- **THEN** its source claim is retained and eject is refused

### Requirement: Regular safe unmount

The system SHALL perform only regular unmount after its source workers have stopped. It SHALL report busy or denied unmounts without force, lazy unmount or a successful removal status.

#### Scenario: Busy filesystem

- **WHEN** another application prevents regular unmount
- **THEN** eject reports the busy condition and does not announce safe removal

#### Scenario: Multiple mounted partitions

- **WHEN** a medium has several mounted partitions
- **THEN** the medium is not reported removable until every relevant mount is regularly unmounted

### Requirement: Separate backup and removal states

The system SHALL distinguish backup coverage from successful unmount. Unknown files can coexist with a successfully unmounted medium but SHALL remain explicit in any backup report.

#### Scenario: Unknown files remain

- **WHEN** selected media are confirmed and regular unmount succeeds while unknown files remain
- **THEN** the UI reports media saved and medium unmounted, with incomplete whole-card coverage

### Requirement: No reader-wide automatic power-off

The system SHALL not automatically power off a shared USB reader as part of regular eject.

#### Scenario: Shared multi-slot reader

- **WHEN** one card finishes while another slot is in use
- **THEN** mdma does not power off or disrupt the other slot
