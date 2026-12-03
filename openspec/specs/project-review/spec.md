# project-review Specification

## Purpose

Project maintainers can review their contributions to a generated workspace, including local edits inside files shared with the Base template.

## Requirements

### Requirement: Review the current project contribution

A generated project's `$project-review` skill SHALL default to reviewing the current working tree against its verified generated baseline. The review SHALL cover project additions, modifications and deletions at their original project locations.

#### Scenario: Mixed ownership in one file

- **WHEN** a project adds a service to the generated Compose file and leaves the inherited service intact
- **THEN** the added service is in scope and the inherited service is available as context
- **AND** a defect arising solely from the inherited service is outside the findings

#### Scenario: Current working tree

- **WHEN** a project has committed customizations, staged and unstaged edits, and a new untracked application file
- **THEN** the review covers their combined effect in the working tree, including the untracked file if Git does not ignore it

#### Scenario: Unmodified generated workspace

- **WHEN** a freshly generated workspace includes rendered project answers and a generated parent profile lock
- **THEN** the skill reports an empty project diff and skips reviewer invocation

### Requirement: Restrict a review to a named Git target

The skill SHALL accept a commit or a base branch and review only project contributions changed by that target. Commit review SHALL exclude unrelated working-tree changes. Base-branch review SHALL use the comparison ref and merge-base rules of the installed reviewer.

#### Scenario: Template update with preserved project overrides

- **WHEN** a commit adopts a new template release, retaining existing customizations and old generated defaults protected by the updater
- **THEN** the commit review reports an empty project diff if there are no project edits

#### Scenario: Reverting a customization

- **WHEN** a commit restores an inherited value by removing a project override
- **THEN** the removal is reviewable at its original project location even when the resulting file matches the baseline

#### Scenario: Feature branch across template releases

- **WHEN** the feature branch updates the template and edits an application while the base branch advances independently
- **THEN** the review covers the application change since the merge base and omits inherited release changes and commits unique to the base branch

### Requirement: Establish and report provenance

The skill SHALL verify the recorded release and source commit for each required baseline. An unverifiable baseline SHALL block the review. Uncertainty limited to individual paths SHALL be reported as a coverage gap, identifying the path and reason.

#### Scenario: Moved tag

- **WHEN** the source release tag resolves to a different commit than the project recorded
- **THEN** the skill reports a blocked review and the mismatched baseline

#### Scenario: Missing evidence for a preserved file

- **WHEN** a generated file could contain either an earlier preserved default or a local override and its origin cannot be verified
- **THEN** the skill discloses the unresolved path and reviews the remaining attributable changes if present

### Requirement: Delegate the scoped review

For a nonempty attributable diff, the skill SHALL invoke the installed `review-agent` skill in a fresh read-only reviewer and pass the scoped diff as its review target. Findings SHALL cite project paths and changed locations, retain the reviewer's priorities, and describe defects attributable to the supplied change. Review preparation and execution SHALL preserve the project's worktree, index and refs.

#### Scenario: Completed delegated review

- **WHEN** the project contribution introduces a defect and an adjacent inherited line contains a separate defect
- **THEN** the reviewer reports the project defect with its priority and location, and the wrapper returns its assessment and material gaps

#### Scenario: Reviewer unavailable

- **WHEN** the installed reviewer skill cannot be resolved, delegation is unavailable or the reviewer fails to complete
- **THEN** the wrapper reports the failed prerequisite or invocation and marks the review incomplete

### Requirement: Distribute the wrapper with the template

The Base template SHALL supply and maintain the project-review wrapper through its existing generation and template-update workflows.

#### Scenario: Installation and subsequent update

- **WHEN** a project is generated or adopts a release introducing the skill, and later adopts a release revising it
- **THEN** the skill is available in the generated project and the subsequent update delivers the revised wrapper while preserving unrelated project-owned skills
