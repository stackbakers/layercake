# template-updates Specification

## Purpose

Derived projects can adopt changes from their recorded template source while retaining their extensions.

## Requirements

### Requirement: Release from the project source

The template-update skill MUST consider the latest stable version tag of the recorded local or remote Git source.

#### Scenario: Major version change

- **WHEN** the source contains a newer stable major release and a prerelease alongside the previous release
- **THEN** the skill selects the stable major release and checks its migration requirements.

### Requirement: Preserve project changes

An update MUST preserve custom installations, mounts, skills and dotfiles and report overlaps for resolution.

#### Scenario: Migration conflict

- **WHEN** a project customization is ambiguous under the new contract
- **THEN** the verified starting state remains on the main branch. The update branch shows the conflict.

### Requirement: Local integration

The skill MUST verify the update before local integration.

#### Scenario: Successful update

- **WHEN** the target release has been applied and project checks pass
- **THEN** the skill reports the integrated revision and required build or restart steps. Secrets, home and running sessions are preserved.
