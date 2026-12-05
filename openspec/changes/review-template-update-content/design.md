## Context

Copier tracks release provenance. Conflict resolution can retain a file even though its policy came from an older release.

## Decisions

- Review all upstream-changed managed paths, including those absent from the candidate diff. Use the verified renders and the starting project revision to distinguish wording from policy.
- Treat inherited approval text as template content. Preserve grants and deliberate project policy established by project evidence.
- For a requested audit of the recorded release, compare with the target render, recover the previous baseline from verified history where useful, and leave the metadata intact.
