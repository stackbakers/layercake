# workspace-profile-updates Specification

## Purpose

Managing sources and revisions separately allows shared and private customizations to be updated independently.

## Requirements

### Requirement: Active profile per checkout

A checkout MUST default to the team profile and allow local selection of a descendant at any depth. The pointer `.local/workspace-path` MUST support an independently versioned directory with `workspace.yaml` and `workspace.lock`. Relative contributions MUST resolve against the declaring file.

#### Scenario: Local selection

- **WHEN** a developer selects a grandchild profile from their own repository
- **THEN** the workspace uses its locked parent chain. Without a pointer, it uses the profile in `.local/workspace/` if present and otherwise the team profile. An invalid explicit pointer or a profile outside the team profile's ancestry tree fails before the build.

### Requirement: Updates in the owning profile

`make update` MUST update the targeted profile's direct parent and layer references. `SCOPE=local` MUST target the locally selected profile. `LAYER` MUST limit selection to one direct layer. A rebuild MUST use the stored revisions throughout the chain.

#### Scenario: Independent adoption

- **WHEN** Anna commits an updated Debug lock
- **THEN** Customer-A continues to use the previous Debug revision until its own update adopts the new revision. Laptop and the team profile keep their locks.

#### Scenario: Second machine adopts private revisions

- **WHEN** Anna runs a private update, commits the changed external lock and adopts it in a second checkout
- **THEN** the second checkout builds the same private layer revision. The update preserves the shared lock, Ben's private revision and running sessions.

### Requirement: Preserve local work

Updates MUST make changes reviewable and preserve local work on conflict. Shared updates MUST run independently of private sources. Releases and shared CI builds MUST exclude private sources regardless of local pointers.

#### Scenario: Dotfiles from a Dockerfile layer

- **WHEN** a layer copies a configuration file into `/home/dev` and Docker mounts the empty home volume
- **THEN** the home contains the file from the image.

#### Scenario: Profile switch with an existing home

- **WHEN** a different profile supplies a changed image for the same checkout
- **THEN** the template MUST use the same home volume and leave its dotfiles under user control.

#### Scenario: Team build from a personally configured checkout

- **WHEN** Anna's local pointer remains set and the private profile source is unreachable
- **THEN** `make build SCOPE=team` MUST build the shared image and `make release OUT=<directory>` MUST produce the project archive. Both use the team profile and lock from app checkout HEAD. Each artifact contains team markers and excludes private markers.

#### Scenario: Neighboring Git source during HEAD export

- **WHEN** the team manifest in app HEAD references `../org-layer`, the lock pins commit A, and the original neighboring repository now contains commit B and uncommitted changes
- **THEN** `make build SCOPE=team` and `make release OUT=<directory>` MUST find the Git source relative to the original manifest location and use commit A. The image contains the contribution from A and the project archive contains the app lock pinning A.
- **AND** if A is inaccessible and absent from the cache, each command MUST fail with the source and revision before producing its artifact.
