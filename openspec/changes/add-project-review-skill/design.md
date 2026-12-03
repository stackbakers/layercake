# Design

## Context

Copier renders variant- and profile-dependent files and records answers, a release tag and the full source commit. The generator subsequently resolves the workspace lock. During updates, some files receive new template contents, while project entry points such as `compose.yaml` retain their existing defaults and overrides. The existing update checker groups project and imported files together for preservation. That grouping alone cannot attribute a line to the project.

The installed `review-agent` accepts a custom review target, inspects the full supplied diff and reports actionable findings against changed locations. It expects its caller to delegate the review.

## Goals / Non-Goals

Keep scope calculation deterministic and inspectable. Keep defect assessment and severity in the existing reviewer. The wrapper operates on generated projects and writes its working data to a private temporary directory outside the checkout. Template development reviews, auto-fixes and template migrations are outside this workflow.

## Decisions

1. **Reproduce the baseline at each endpoint.** Resolve the tracked Copier answers for the selected revision, verify the release tag against the full source commit, and render with the recorded answers and the project's pinned Copier version. Reuse the release and update tools' source validation and safe render settings. Reject uncorroborated changes to provenance before using them to select a source. Raw Jinja files and a render of the latest release can both yield false project edits.
2. **Account for generated and retained state.** Verify generated lock entries against the recorded manifest and pinned profile inputs without advancing branch selectors. For files retained by the updater, trace the relevant generation or update revision to its verified rendered default. Carry that default forward while the file remains protected. A commit message or path prefix alone does not establish origin. If only a particular file lacks sufficient evidence, list that file and the missing evidence separately.
3. **Construct the actual review target.** For the default invocation, compare the effective baseline to the working tree, including tracked entries and non-ignored untracked entries. For a named commit compare with its first parent (use the generated baseline at a root commit). For a named branch use the merge base and upstream selection specified by `review-agent`. Read historical targets from Git objects. Keep file operations, old and new ranges, project-relative paths and enough context for each hunk. Read symlink entries as links.
4. **Compare changes across baseline versions.** For a bounded target, derive the project edits on each side relative to its own effective baseline. Map those edits onto the actual old-to-new project diff. Retain newly introduced, modified and removed customizations, discard inherited baseline transitions and unchanged customizations, and mark ambiguous attribution as a gap. A path filter would include upstream-only hunks in mixed files. Looking only at the final override would also miss a commit that deletes an override.
5. **Delegate the filtered diff as a custom target.** The skill resolves the installed `review-agent/SKILL.md` and gives a fresh read-only reviewer its path, the scoped patch, endpoint information and the project context. The reviewer can inspect surrounding code and tests. Require findings to overlap a scoped change and use its original coordinates, including the old side for a deletion. Return the reviewer's findings and assessment with any scope gaps. Distinguish an empty diff from an unavailable or failed review. A local developer-specific absolute skill path would break generated installations.

## Risks / Trade-offs

- **Ambiguous provenance** → Block if the shared baseline cannot be established. For isolated gaps, name affected paths even when the remaining scope is empty.
- **Changing inputs during review** → Bind the handoff to the captured diff and endpoint identifiers. Report if the working tree changes underneath a review so the result describes the captured target.
- **First adoption on older releases** → The saved older update checker treats an unfamiliar skill path as project-owned and can reject newly staged files. For that transition, document using the checker from the verified target release with the original state record after verifying the newly delivered skill against its render. A pre-existing project-owned skill at the same path is a collision to report before replacing files. Test the transition starting with the actual prior checker.

## Migration Plan

Ship the wrapper under `template/.agents/skills/project-review/`. Register it in both the updater's managed set and the checker's ownership classification. Verify first adoption and a second template update in a generated project. The installed reviewer remains a runtime dependency supplied by the agent environment. The feature adds no project configuration or persistent review state.
