# Proposal

## Why

The base template lets agents edit a repository immediately for simple tasks. A committed plan gives implementers and reviewers the same scope, and an independent review confirms that fixes address the findings before release.

## What Changes

- Require a plan before implementing repository changes of any size. In an OpenSpec project, reuse a matching change or create one from the request or existing plan, and commit its planning artifacts before implementation.
- Use `delegate-change` when available for an OpenSpec change. Otherwise, assign a suitable implementation agent from section 7 to use `openspec-apply-change`.
- Treat projects without OpenSpec as a normal case. Use a written plan and assign an implementation agent directly.
- For both directly assigned paths, select implementation, review and repair agents from the approved model catalog. Repeat independent reviews with `review-agent` after fixes until the complete change passes review.
- Align the planning commit and reviewed final commit with the template's existing local release rules.

## Capabilities

### New Capabilities

- `agent-change-workflow` covers how the generated agent guidelines direct planning, implementation and independent review of repository changes.

### Modified Capabilities

## Impact

The implementation edits the English instructions in `template/AGENTS.md`, which Copier delivers to generated projects. The workflow uses the existing skills and model catalog.
