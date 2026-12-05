## ADDED Requirements

### Requirement: Review adoption of upstream changes

The template-update skill SHALL review upstream changes against the verified previous and target template contents and the starting project. The review SHALL include upstream-changed managed paths absent from the candidate diff and SHALL preserve independently evidenced project policy and approvals.

#### Scenario: An inherited approval rule was translated

- **WHEN** a managed file only translates an inherited approval rule and the new template changes that rule
- **THEN** the update adopts the new rule and retains any genuine project additions.

#### Scenario: Project intent is unclear

- **WHEN** an overlapping substantive project change cannot be resolved from project evidence
- **THEN** the skill asks the user before integrating the affected update.

#### Scenario: The recorded release needs an audit

- **WHEN** the user requests an audit of an update to an already recorded release
- **THEN** the skill checks managed files against that release and only changes content under an authorized correction, leaving Copier provenance intact.
