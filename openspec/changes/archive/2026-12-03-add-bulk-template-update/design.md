# Design

## Context

Copier renders the base repository's template/ tree. The existing template-update skill already verifies release metadata, integrates locally and documents interrupted updates. The coordinator can use those decisions and recorded checks directly.

## Goals / Non-Goals

Keep target selection, scheduling and reporting in the coordinator. Keep release selection, project checks, integration and recovery inside the target's single-project workflow. A batch supplies no authorization for publishing or privileged checks.

## Decisions

- Place the English SKILL.md, UI metadata and Python standard-library helper under template/.agents/skills/bulk-template-update/. A maintenance-only installation would miss other generated checkouts.
- Accept one path per argument. Before validation or launch, remove inherited Git repository, index, object-store and worktree redirections. Compare canonical paths with Git's top-level and resolved common directory. Check all pairs before launch so a later input cannot invalidate an earlier update. Recheck identity immediately before each launch.
- Use synchronous subprocess argument vectors and fresh codex exec -C sessions. A shared conversation would carry earlier project context forward. Pass only the active target, its own state directory and fixed instructions to invoke the target-local skill. Retain normal runtime permissions. Session separation is a workflow boundary, not a filesystem sandbox.
- Allocate a private batch directory outside all input trees with a separate numbered directory per entry. Give each worker only its own directory for the checker copy, update state and final report. Equal basenames therefore remain distinct.
- Request structured output using the CLI output schema and a target-specific result file. Validate exit status, target identity, outcome and required evidence. Bind an updated result to the recorded integration commit on the target branch and successful single-project review. Accept already-current only with matching baseline and target source commits. Record the outcome before advancing. Preserve recovery files and diagnostic branches on failure.

## Risks / Trade-offs

- A worker can stop after writing partial changes. Retain the target-specific record and direct the operator to the single-project recovery procedure.
- A supervisor interruption can leave worker liveness uncertain. Confirm termination and inspect its state before another launch or retry. Never blindly repeat the render.

## Migration Plan

Ship through the normal base release. Exercise both generation and update from a previous baseline with local Copier fixtures. The existing template-update entry point remains available independently.
