## Context

Copier tracks release provenance. Conflict resolution can retain a file even though its policy came from an older release.

## Decisions

- Review all upstream-changed managed paths, including those absent from the candidate diff. Compare managed paths with the target render to detect inherited differences even in unchanged paths. Use the verified renders, starting project revision and available history to distinguish wording from policy.
- Treat inherited approval text as template content. Preserve grants and deliberate project policy established by project evidence.
- For a requested audit or correction of the recorded release, compare with that release's render even if a newer release exists, recover the previous baseline from verified history where useful, and leave the metadata intact.
