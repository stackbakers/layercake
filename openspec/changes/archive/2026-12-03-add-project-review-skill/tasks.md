# Tasks

## 1. Establish the generated baseline

- [x] 1.1 Implement verified baseline rendering in a temporary directory using the recorded source, tag, full commit and answers. Test variant substitutions, a missing baseline and a moved tag.
- [x] 1.2 Attribute generated locks and update-protected defaults using pinned inputs and project history. Test an untouched profiled project, a preserved old default and an ambiguous origin with a named coverage gap.

## 2. Produce the project diff

- [x] 2.1 Build the default scope from the current project tree and its effective baseline. Assert the exact paths and line ranges for new files, mixed-file hunks, deletions and combined staged and unstaged edits. Verify ignored untracked files stay out and project refs, index entries and working files remain intact.
- [x] 2.2 Implement commit and base-branch selection and two-sided attribution. Verify a pure template upgrade, a removed project override, concurrent inherited and local edits in one file, and a diverged base branch. Check that unrelated local work is absent from a commit review.

## 3. Deliver and exercise the skill

- [x] 3.1 Write the discoverable project skill with default, commit and branch examples and the scoped delegation instructions. Validate the skill package and exercise empty scope, missing reviewer and interrupted invocation to verify the reported outcomes.
- [x] 3.2 Register the wrapper in update ownership rules and document first adoption with the older checker. Test generation, upgrade from a release without the wrapper, update of an installed wrapper, and safe handling of a pre-existing project skill with the same name.
- [x] 3.3 Invoke the delivered wrapper with the real installed `review-agent` on an isolated generated project. Seed demonstrable, distinct defects in an inherited line and a project edit. Verify a fresh reviewer was invoked, the reported defect overlaps the project edit with the correct location and priority, and there is no inherited-only finding.
- [x] 3.4 Run the template repository checks and record the results alongside the live delegation result. Verify that generated projects receive the wrapper and helper without requiring an installation of the reviewer during generation.

## Verification

- The template check target passed with 162 tests passing and four opt-in Docker host tests skipped. Shell syntax checks passed as part of the target.
- The repair tests cover retained defaults at shallow history boundaries, template file moves with and without inherited edits, short files with retained overrides, ambiguous moves, and project-only renames.
- Working-tree tests cover staged executable modes with `core.fileMode=false`, symbolic-link checkouts with `core.symlinks=false`, edited link targets, and file-type changes with symbolic links enabled.
- Clean-conversion tests cover Git attributes in the working tree and the verified render, corroboration of a release through normalized Git content, and comparable and unresolved paths with configured external filters. The clean, smudge, and process filter sentinels remained absent.
- The skill package validator and strict OpenSpec validation passed. Generated-project integration tests exercised the delivered helper without an installed reviewer in the project.
- The documented release bootstrap extracted the wrapper and its dependencies outside the project for the live delegation check on `2f2d35c`. A fresh installed `review-agent` received the captured contribution from that installation and reported one P1 at `infra/calculator.py:5` for the local CLI regression. The inherited defect was outside the findings. The review completed with no coverage gaps or working-tree drift.
- The repeat live delegation check used a generated project with a Git `ident` attribute. The repaired helper scoped only old and new line 4 of `sample_tool.py`. The installed reviewer reported one P1 at that location for a local average calculation that returned `0` for inputs with an expected quotient of `0.5`. The review completed with no coverage gaps or working-tree drift.
