# Tasks

## 1. Plan and assign repository changes

- [ ] 1.1 Replace the simple-task shortcut in section 2 of `template/AGENTS.md` with the planning rule. Walk through a small unplanned edit, an existing written plan and a previously committed OpenSpec change. Verify that each OpenSpec case reaches implementation with the matching planning artifacts committed.
- [ ] 1.2 Document the implementation choice in section 2. Verify that a committed OpenSpec change goes to `delegate-change` when available and to an implementer using `openspec-apply-change` otherwise. Walk through a project without OpenSpec and verify that the agent can proceed directly from an existing or newly written plan.

## 2. Review and release

- [ ] 2.1 Describe the common review cycle for both directly assigned paths, with role-specific model choices from sections 6 and 7. Trace a finding through repair, checks, commit and a fresh independent `review-agent` review of the entire change. Verify that another finding triggers another round.
- [ ] 2.2 Align section 3 with the planning commit and the review cycle. Check that a planning-only request can end with the proposal, that the preparatory commit and repair rounds receive no release tags, and that tagging requires passing checks and a complete review of the final commit without open findings.
- [ ] 2.3 Read sections 2, 3, 6 and 7 together against the scenarios in `specs/agent-change-workflow/spec.md`. Run `git diff --check` and inspect the implementation diff for changes outside the template instructions and this change's task tracking.
