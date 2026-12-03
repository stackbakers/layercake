# Tasks

## 1. Target selection

- [ ] 1.1 Implement the ordered path preflight in the template skill's Python helper. Test missing paths, subdirectories, spaces, relative paths, symlink aliases, nested roots, linked worktrees and unrelated clones with real temporary Git repositories.
- [ ] 1.2 Sanitize Git environment overrides for validation and execution. Verify that a pre-set index or Git directory for a different repository cannot redirect either step.

## 2. Serial execution and results

- [ ] 2.1 Launch fresh target-local sessions with private per-entry storage. Use a fake Codex executable to record process start and termination, target, instructions and state directory. Assert ordered non-overlapping execution and separate state for same-named checkouts.
- [ ] 2.2 Validate worker evidence and emit the ordered per-input report. Exercise updated, current, skipped and blocked outcomes, including a missing target skill, process failure and malformed or mismatched results.
- [ ] 2.3 Test a worker that leaves a diagnostic branch and returns an approval blocker. Verify that the next independent target completes and the first target's branch and recovery record remain available.

## 3. Skill delivery

- [ ] 3.1 Write English SKILL.md and UI metadata explaining path input, delegation, blockers and recovery. Validate the skill and check its example against the helper's actual arguments.
- [ ] 3.2 Extend local Copier fixtures to generate a project and update an older baseline. Verify both operations deliver the bulk skill, its helper and the target-local template-update skill.
- [ ] 3.3 Run the base repository's relevant test suite and inspect the final diff for unrelated template or generated-project changes.
