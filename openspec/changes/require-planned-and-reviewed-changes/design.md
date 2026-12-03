# Design

## Context

Copier ships `template/AGENTS.md` as a plain file. Section 2 currently lets agents handle simple tasks directly. Section 3 describes local commits, checks and tags. Sections 6 and 7 already cover model selection. The implementation therefore belongs in the instructions delivered to each project.

## Goals / Non-Goals

Give agents one place to choose the workflow for repository edits. Keep model selection and local release details in their existing sections. Skill installation, runtime automation and changes to individual generated projects are outside the scope of this change.

## Decisions

- Put the planning and implementation choice in section 2, where the agent decides how to start work. Carry an existing plan into a matching OpenSpec change or create the change if needed. This makes the same decisions available to both implementation skills. A previously committed, up-to-date change already satisfies the planning requirement.
- Let `delegate-change` own review on its path. Describe the review and repair cycle once for the other two paths. A direct implementer can use a written plan when OpenSpec is unavailable, including in projects where the CLI is installed but the project has no OpenSpec root.
- Cross-reference sections 6 and 7 for role-specific choices. This lets the coordinator select a suitable available model and reasoning level for each assignment as complexity changes between implementation, review and repair.
- In section 3, distinguish a planning-only request from an implementation request that requires a committed OpenSpec change. The planning commit records the scope. A version tag belongs to the final, successfully checked and reviewed implementation commit.

## Risks / Trade-offs

- A simple edit now takes a planning step. Keep the plan proportional to the change and reuse an existing suitable plan.
- A reviewer who sees only the latest fix could miss an earlier defect. Supply the original plan, the full implementation diff and the latest commit to each independent review.
