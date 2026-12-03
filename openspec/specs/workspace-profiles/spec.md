# workspace-profiles Specification

## Purpose

Profiles allow teams and individuals to derive independent development environments from the same base.

## Requirements

### Requirement: Linear inheritance

A profile MUST support at most one parent profile and an ordered list of reusable layers. Each profile MUST be usable as a generator source and as the parent of any number of further profiles, including descendants of personal profiles.

#### Scenario: Project from a grandchild profile

- **WHEN** a team profile extends an organization profile with a volume and adds a toolchain
- **THEN** an independent Git project generated from it contains both contributions in parent-to-child order and can serve as the base for another profile.

#### Scenario: Branching and profile selection

- **WHEN** Anna derives from the team profile, defines Laptop and Debug as children of her profile, and derives Customer-A from Debug
- **THEN** she can switch between Laptop and Customer-A in the same app checkout. The effective stack contains the contributions along the selected parent chain. Switching preserves app sources, branch and team manifest.

### Requirement: Unambiguous contributions

The system MUST independently combine Docker build stages, Compose services and mounts. It MUST report cycles, multiple parents, inconsistent revisions and unresolved target conflicts with their origin before the build.

#### Scenario: Competing mounts

- **WHEN** two layers select different sources for the same target path
- **THEN** validation identifies both contributions and requires an explicit selection in the derived profile.

### Requirement: Terminal-independent entry points

The base MUST provide Git, container operation, a persistent home, the provision-vm and template-update skills, optional SSH agent and local X11 integration, and configurable shell and multiplexer entry points.

#### Scenario: Developer changes multiplexer

- **WHEN** a layer installs and selects Zsh and Screen
- **THEN** `make shell` opens Zsh and `make mux` reconnects to the same Screen session after detachment, even without DISPLAY or an SSH agent.

### Requirement: Automated acceptance

`make acceptance` MUST test generation, actual builds and runtime, SSH, local X11, headless operation, conflicts and persistent homes on a suitable Linux runner. Missing mandatory prerequisites MUST result in a failure status.

#### Scenario: Three independent checkouts

- **WHEN** two developers use different private settings and CI builds only the team profile
- **THEN** the suite verifies the shell, session and toolchain inside the container, team service reachability, mount contents and the absence of private test markers from the shared image and release archive.

### Requirement: Profile identity and external sources

The generator MUST resolve profile references using the Git source, repository-relative manifest path and pinned commit. The public Make entry point MUST support separate local sources and authorized SSH sources along the parent chain.

#### Scenario: Two profiles at the same commit

- **WHEN** Laptop and Debug reside in two subdirectories of the same commit and Customer-A names Debug as its parent
- **THEN** the generator loads the Debug manifest and distinguishes both profiles during ancestry and cycle checks. A contribution declared as `./dotfiles` in the Debug manifest MUST supply content from the Debug subdirectory during the build, even if the repository has a contribution of the same name at its root.

#### Scenario: Separate generator sources

- **WHEN** `make generate` uses a local template, a separate profile checkout and a parent repository accessible over SSH with a supplied agent
- **THEN** the generated project contains the contributions from the selected chain and can resolve the stored sources again after the toolchain container exits.

### Requirement: Checkouts and services

Each checkout MUST have its own development containers and home. The same published team service MUST be accessible in both clones concurrently through dynamically assigned host ports. Up MUST start all active runtime services and their dependencies and remove deselected managed service containers from this checkout while preserving named volumes.

#### Scenario: Profile switch with two running clones

- **WHEN** Anna and Ben start two clones of the same app without manual name overrides and Anna deselects a service with a published port
- **THEN** each team service instance is reachable through its separately discovered host port. Homes are separate, Ben's container keeps running and Anna's service releases its port and finds its previous volume data when reactivated.

#### Scenario: Fixed host port already in use

- **WHEN** two clones request the same fixed host port on the same address using the same protocol
- **THEN** the second start MUST report the port conflict. The first service remains reachable.
