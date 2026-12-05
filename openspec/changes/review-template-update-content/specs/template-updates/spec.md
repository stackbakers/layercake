## ADDED Requirements

### Requirement: Review adoption of upstream changes

The template-update skill SHALL review upstream changes against the verified previous and target template contents and the starting project. The review SHALL include upstream-changed managed paths absent from the candidate diff and managed paths that differ from the target render, even when unchanged by the release and the candidate. It SHALL preserve independently evidenced project policy and approvals.

#### Scenario: An inherited approval rule was translated

- **WHEN** a managed file only translates an inherited approval rule and the new template changes that rule
- **THEN** the update adopts the new rule and retains any genuine project additions.

#### Scenario: Project intent is unclear

- **WHEN** an overlapping substantive project change cannot be resolved from project evidence
- **THEN** the skill asks the user before integrating the affected update.

#### Scenario: The recorded release needs an audit or correction

- **WHEN** the user requests an audit or correction of an already recorded release
- **THEN** the skill checks managed files against that release even if a newer one exists and only changes content under an authorized correction, leaving Copier provenance intact.
