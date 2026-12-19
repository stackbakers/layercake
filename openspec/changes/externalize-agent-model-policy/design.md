# Design

## Context

Sections 2 and 5 depend on sections 6 and 7. Workspace layers already supply read-only mounts from pinned Git sources.

## Goals / Non-Goals

Keep assignments and final responses consistent across tools. Leave agent installation, model switching, permission checks and the independent review workflow unchanged.

## Decisions

- Keep section 6 for general criteria and section 7 for policy lookup. Prefer a trusted project file at `.agents/model-policy.md` over the optional layer file at `/opt/layercake/model-policy.md`. Selecting a single policy avoids merging conflicting lists. If neither exists, use available models.
- Limit policy authority to model selection. Keep the specific catalog and effort mapping in a worked example using an existing mount, avoiding a new manifest key or Copier question.

## Risks / Trade-offs

- A host agent may lack the workspace mount. The project file works on both host and container.
- A policy may list unavailable models. Verify suitability and respect explicit restrictions. Report a missing choice instead of inventing one.

## Migration Plan

Teams wanting the previous catalog can opt into the example or copy its policy into their project. Removing the optional policy restores the generic defaults.
