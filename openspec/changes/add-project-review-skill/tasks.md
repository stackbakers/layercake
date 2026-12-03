# Tasks

## 1. Establish the generated baseline

- [ ] 1.1 Implement verified baseline rendering in a temporary directory using the recorded source, tag, full commit and answers. Test variant substitutions, a missing baseline and a moved tag.
- [ ] 1.2 Attribute generated locks and update-protected defaults using pinned inputs and project history. Test an untouched profiled project, a preserved old default and an ambiguous origin with a named coverage gap.

## 2. Produce the project diff

- [ ] 2.1 Build the default scope from the current project tree and its effective baseline. Assert the exact paths and line ranges for new files, mixed-file hunks, deletions and combined staged and unstaged edits. Verify ignored untracked files stay out and project refs, index entries and working files remain intact.
- [ ] 2.2 Implement commit and base-branch selection and two-sided attribution. Verify a pure template upgrade, a removed project override, concurrent inherited and local edits in one file, and a diverged base branch. Check that unrelated local work is absent from a commit review.

## 3. Deliver and exercise the skill

- [ ] 3.1 Write the discoverable project skill with default, commit and branch examples and the scoped delegation instructions. Validate the skill package and exercise empty scope, missing reviewer and interrupted invocation to verify the reported outcomes.
- [ ] 3.2 Register the wrapper in update ownership rules and document first adoption with the older checker. Test generation, upgrade from a release without the wrapper, update of an installed wrapper, and safe handling of a pre-existing project skill with the same name.
- [ ] 3.3 Invoke the delivered wrapper with the real installed `review-agent` on an isolated generated project. Seed demonstrable, distinct defects in an inherited line and a project edit. Verify a fresh reviewer was invoked, the reported defect overlaps the project edit with the correct location and priority, and there is no inherited-only finding.
- [ ] 3.4 Run the template repository checks and record the results alongside the live delegation result. Verify that generated projects receive the wrapper and helper without requiring an installation of the reviewer during generation.
