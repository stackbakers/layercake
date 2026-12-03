# Proposal

## Why

A generated project contains application code alongside files supplied by the Base template. A repository-wide review can send maintainers findings about inherited code, while excluding entire template paths would hide project changes inside shared files.

## What Changes

- Ship a `$project-review` skill that asks the installed `review-agent` to review the current project's contributions, including local edits inside generated files.
- Support an explicit commit or base branch for change reviews. Use each endpoint's verified template baseline to distinguish project changes from a template update.
- Report the difference between an empty project diff, a completed review, and a review with unavailable provenance or tooling.

## Capabilities

### New Capabilities

- `project-review` covers review scope, delegation and reporting for projects generated from the Base template.

### Modified Capabilities

## Impact

Generated projects gain a template-managed skill and a read-only helper. Generation, template update ownership checks and their tests must account for its installation and subsequent updates. Running the skill requires the project's pinned Copier version, access to the recorded baseline and a session that can delegate to the installed `review-agent`.
