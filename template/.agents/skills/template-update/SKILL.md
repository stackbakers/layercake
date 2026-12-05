---
name: template-update
description: Update a generated project from its recorded Copier baseline to a verified template release with $template-update. Supports interrupted updates, requested audits and corrections of a recorded release, and separately requested legacy migrations. Use other workflows for image or package updates alone.
---

# Update a generated project

Read the project rules and the [workspace update guide](../../../docs/workspace.md#updates-and-team-releases).
Copier metadata establishes the baseline. A remote named `template` or shared Git
ancestry is insufficient. Never merge the development repository, use
`--allow-unrelated-histories`, or fall back to a legacy migration automatically.

An update request authorizes the necessary local commits and integration into the
project's main branch. For analysis, read only. Respect narrower task boundaries.
Pushing, publishing, deploying, changing the host and restarting containers
require separate requests or approval. Preserve local approvals, `.env`,
`openspec/` and `.agent-delivery/`. Do not automatically stash, reset, rebase or
discard others' work. Resolve conflicts individually.

## 1. Select the release

1. Check for an interrupted update first. If one exists, follow [Resume an
   interrupted update](#resume-an-interrupted-update). Stop if you cannot
   establish which update the state belongs to.
2. Use Python 3.11+, Git 2.27+ and **Copier exactly 9.19.1** for updates.
   Follow the project installation instructions. Do not install with sudo,
   pass `--trust` or authorize automatic tasks, migrations or Jinja extensions.
   Set `COPIER_PYTHON` to the interpreter with Copier and its dependencies.
   For pipx, use the Python interpreter in its Copier environment. A `copier`
   executable on PATH does not make the module importable in system Python.
3. The read-only [checker](scripts/check-update.py) examines the worktree and
   index, including untracked files, detached HEAD and active merge, rebase,
   cherry-pick, revert, sequencer and bisect operations. Stop for any of
   these conditions. It clones the source temporarily outside the project and
   leaves project files and Git refs untouched.
4. Verify the tracked `.copier-answers.yml` contains `_src_path`, a stable
   `_commit` tag, full `_source_commit` and `project_name`. Check the source
   against the request without printing credentials. Exclude self-updates of
   the development repository. The old tag must still identify the stored
   commit. For a missing, forged, moved or unreachable baseline, stop before
   making changes and offer a separate [migration](references/migration.md).
   Never invent metadata.
5. Determine the target branch from `origin/HEAD` or an unambiguous `main`
   or `master`. Verify explicit choices and clarify ambiguity. Record the
   original branch. Its metadata must match the main branch. Leave feature
   branch work on that branch.
6. For a requested audit or correction of the recorded release, follow [Audit
   and correct a recorded release](#audit-and-correct-a-recorded-release) with
   the recorded tag. Otherwise, without an explicit target, the checker selects
   the numerically latest stable `vMAJOR.MINOR.PATCH`, including across major
   versions. Report source, baseline and target with full commits before writing.
   If the source commits match, report that the recorded release is current and stop.
   For an interface change, compare `source_interface` with `target_interface`
   and read the applicable migration instructions.

Resolve the checker path relative to this skill. For example:

```sh
COPIER_PYTHON=/path/to/copier-environment/bin/python
"$COPIER_PYTHON" /path/to/skill/scripts/check-update.py plan \
  --project /path/to/project --ref v1.1.0
```

Save the JSON state **outside the worktree**, in the session or a private
temporary directory. Record the project root, original, target and update
branches, original and base project commits, source address, old source commit
and target ref and commit. Add the selected checks before execution, and the
phase, HEAD, changed paths, results and blockers after each step. The plan
alone provides no evidence of integration. Keep secrets and local approvals
private. Never commit the state file to the project. Before rendering, save
a copy of the installed checker outside the worktree for inspection, review
and recovery until the new state has been verified.

When the target release first delivers `$project-review` or
`$bulk-template-update` to this project, follow
[First adoption of template skills](#first-adoption-of-template-skills) before rendering.

## 2. Render once on a separate branch

1. Immediately before starting, repeat the read-only `plan` with the same
   `--ref`. Compare the fields and verify clean Git state and unchanged main
   branch and source tags. Use this check only before the first render.
2. Run `git switch -c <update_branch> <base_commit>`. The plan chooses
   `chore/template-update` or an unused suffix. If the `chore` namespace is
   occupied, it uses `chore-template-update[-N]`. Preserve existing branches.
   Record the branch and phase before starting Copier.
3. From the project root, run exactly once with the resolved full target commit:

   ```sh
   "$COPIER_PYTHON" infra/template-update.py --ref <target_commit>
   ```

   Copier renders and merges the update. Do not substitute a moving branch,
   custom file copier or `copier recopy`. After rendering a profile project,
   the updater runs the same team resolver as `make update` and refreshes the
   shared `workspace.lock` only. Record the phase and exit code. Even on
   failure, preserve the branch and partial changes for inspection. Never
   rerender blindly.
4. Run `inspect --state /external/path/update.json`. Read the diff and
   `.copier-answers.yml` together. Retain the source and existing answers as
   specified by the applicable runtime migration. Require
   `_source_commit == target_commit` and `_commit` to match `target_ref` or
   a verified alias tag in the same major version on the same commit. With
   multiple tags, Copier may store Git's preferred name. The checker resolves
   both tags again if they differ. Missing or moved tags block integration.
   A cross-major alias blocks integration and recovery even on the same commit,
   because a subsequent automatic update could track the wrong major release.
   Select a release with a unique major tag on its own commit. Preserve the
   diagnostic branch, do not render again or manually edit metadata. Stop for
   other discrepancies. Review project-owned extensions and local approvals
   path by path. Clarify unresolved project decisions with the user.

## 3. Review, test and integrate locally

1. Inspect `git ls-files --unmerged`, inline conflict markers in both worktree
   and index, and rejected patches (`.rej`). A worktree resolution can leave a
   staged conflict. Run `review --state /external/path/update.json` for these
   checks and both `git diff --check` and `git diff --cached --check`. Inspect
   ignored artifacts with `git status --ignored --short`. Resolve genuine
   conflicts. A standalone `=======` may be an RST underline. Opening, closing
   and diff3 base markers are suspicious even in incomplete blocks. Review
   intentional literal markers in context and add evidence for the exact
   reviewed content to the external record. For example:

   ```json
   {"literal_marker_reviews": [{"path": "docs/merge-example.txt", "sha256": "<SHA-256 of the entire file>", "reason": "Reviewed teaching example containing intentional markers."}]}
   ```

   Use the exact relative Git path and full 64-character lowercase hex digest
   (for example from `sha256sum`). A changed file requires a new review.
   Different marker contents in the index and worktree remain blocked, as do
   stale, unused or unsubstantiated records. Evidence cannot exempt unmerged
   entries, rejected patches or whitespace errors. The marker check supersedes
   only Git's `leftover conflict marker` diagnostic, which can flag RST
   underlines. All other diff errors still block integration. Leave the main
   branch at the base commit while resolving conflicts. Preserve solutions
   and local approvals.
2. Read the entire diff against `base_commit`, including staged, untracked and
   deleted files. Complete the [managed content review](#review-managed-content)
   or the review for a [recorded-release correction](#audit-and-correct-a-recorded-release).
   Stage reviewed paths individually with `git add`. Select project checks
   from the README, AGENTS.md, `project.mk` and changed components. State them
   before running them.
   For example, check Compose configuration after a Compose change and run
   relevant application tests. Derivative projects may use other tests than
   the template. Obtain applicable approval for privileged host/runtime checks.
   Report missing checks, existing failures and new failures separately.
   A required check that cannot run blocks integration.
3. After a failing check, stay on the update branch. Fix the issue within scope
   or report the blocker. Repeat affected content reviews and checks after edits
   and record the associated diff or HEAD. The checker reviews Git state and
   metadata. Project checks and authorization to integrate remain separate
   responsibilities.
4. After conflicts are resolved and required checks pass, create an English
   Conventional Commit such as `chore(template): update to v1.1.0`. Run the
   hooks. If a hook changes files or the commit fails, stop and recheck the diff
   and affected checks. Verify the committed target metadata and clean status.
5. Repeat `review` on the update branch. Verify the main branch still identifies
   `base_commit`. Otherwise follow the recovery instructions. Save the full
   **reviewed project update commit** as `integration_commit` before switching.
   `target_commit` identifies the template source commit. Run
   `git switch <target_branch>` and `git merge --ff-only <update_branch>`.
   On failure preserve the branch without a forced reset or merge.
6. Run `inspect` and `review` on the main branch using the same state file.
   They report `phase: integrated` only if the main branch is exactly at
   `integration_commit`, descends from the base, has the verified metadata and
   has clean Git state. An existing update branch must point at that commit.
   Additional unreviewed commits block completion. After verified integration,
   delete the branch you created with `git branch -d` while on the main branch.
   Return to the original branch if different, keeping its independent content.
   Report release, source commit, target branch, integration commit, checks and
   remaining host steps. Leave pushing, restarting or deploying to a separate
   request.

## Review managed content

Verify both source tags against the recorded full commits in a private source
clone. Use the pinned Copier version to render those exact commits into separate
temporary directories with `copier.run_copy`, `defaults=True`, `unsafe=False`
and the corresponding non-metadata answers from `base_commit` and the candidate.
Keep the safe rendering settings from section 1. Apply each release's template
exclusions and the starting updater's ownership exclusions to determine managed
paths. Use the starting project tree and the recorded first-adoption or migration
decisions to resolve ownership. Keep temporary renders and answers private.

Compare the old render, target render, starting project tree and candidate.
Review every upstream-changed managed path, even if absent from the candidate
diff. Compare all managed paths with the verified target render to find inherited
differences, including paths unchanged by both the release and the candidate.
Include additions, removals, renames, file types and modes, and review other
managed changes made by the candidate. Use `base_commit` for the starting project,
including when the update was interrupted.

Apply the target semantics where the starting project matches the old render in
meaning. Equivalent translations and rewordings can be replaced by upstream
wording. Compare the scope, conditions and effects of instructions, including
approval wording. Preserve deliberate project policies and existing grants
supported by project evidence. Use verified history and project evidence to assess
inherited differences and apply the target semantics where they establish that
the project retained outdated template content. If evidence leaves a material
difference unresolved, ask before changing it or integrating. Keep project-owned
and imported files protected as specified by the workflow.

Record the reviewed paths, evidence of target adoption and genuine retained
differences with their reasons in the external state. Bind the review to the
candidate diff or commit, and report retained differences and any blockers.

## Audit and correct a recorded release

For an explicit audit or correction, run the read-only `plan` with `--ref` set
to the tag recorded on main, even if a newer release exists. Verify
`already_current` and use the reviewed main commit as the project snapshot.
Render the verified recorded release outside the worktree and compare all managed
content with the snapshot. Recover the previous baseline and project tree immediately before
the update from the update record or Git history when available. Verify the
historical tag and full source commit before rendering it. Include managed paths
removed by the recorded release when the historical baseline is available. If
the previous baseline cannot be verified, report that limit. Use the same
semantic criteria to assess differences, and ask about material discrepancies
whose origin or intended policy remains unclear.

Report findings from the read-only audit. For an authorized correction, verify
the plan and a clean, unchanged base before creating its separate update branch.
Edit only justified managed paths and record the review against the pinned
render and audited snapshot. Verify `.copier-answers.yml` is byte-for-byte
unchanged from `base_commit` before and after integration. Skip section 2 and
use section 3 for conflict and ownership checks, project checks, commit review
and verified fast-forward integration. Use the same-release plan as the review
state and record the correction commit as `integration_commit`. This workflow
requires no `copier update` or lock refresh.

## First adoption of template skills

Check the verified target release for newly delivered skills. An older checker
can classify a newly delivered skill directory as project-owned. Preserve that
checker and the original JSON state. After `plan` verifies both releases,
extract the target checker's exact Git blob from the verified template source
commit into a private directory outside the project.

```sh
git -C <verified-source-clone> show \
  '<target_commit>:template/.agents/skills/template-update/scripts/check-update.py' \
  > <private-directory>/target-check-update.py
"$COPIER_PYTHON" <private-directory>/target-check-update.py \
  preflight-bulk-template-update --state <private-directory>/update.json
```

Use `preflight-project-review` for `.agents/skills/project-review/` and
`preflight-bulk-template-update` for `.agents/skills/bulk-template-update/`.
Run the applicable preflight before switching branches or rendering. It verifies
the recorded releases again and checks for local entries at the new skill path.
Preserve the existing skill and stop on a collision. When preflight reports
first adoption, render once as usual with the installed updater. Use the
extracted target checker with the same
state for `inspect` and `review` through integration. Its `review` verifies
the new package's files and modes against the pinned target render before
accepting the adopted skill. Keep the saved older checker available for the
documented lock refresh and recovery steps.

## Resume an interrupted update

Use the prior state record and diff to identify the update. A branch name
alone is insufficient. First run `inspect --state ...` and compare the phase,
HEAD and paths with the record. Clarify missing evidence. Keep others'
changes intact. Do not select a new release, create a second branch or repeat
`copier update`.

| Interruption | Recovery |
| --- | --- |
| Conflicts, HEAD still at base commit | Preserve resolutions on the recorded update branch. Resolve outstanding conflicts, then return to section 3. |
| Check failed before commit | Repair the current changes and repeat affected checks. |
| Update commit exists | Verify ancestry, all intermediate commits and diffs, and clean status. Bind the managed content review and checks to that commit, then check integration. |
| Copier succeeded, profile resolution failed | On the recorded update branch check target metadata, exit code and output. Restore access to the shared sources, run `refresh-profile-lock --state …` using the saved checker, then continue review and project checks. |
| Copier failed, metadata still at baseline or render partial | Inspect state and diagnostics. Missing target metadata blocks review. Continue only with demonstrably complete changes. |
| Main branch changed | Stop and preserve the update branch and its resolutions. Report both states. Agree on a new plan and repeat checks before integrating with the changed branch. Avoid an automatic rebase, reset or second render. |
| Fast-forward succeeded, cleanup interrupted | Use the same `inspect` and `review` on the target or restored original branch. Require a recorded `integration_commit`, main branch at that exact descendant of `base_commit`, target metadata, clean state and an unchanged separate original branch. The checker inspects the integrated tree even if the original branch has older metadata. An existing update branch must identify the same commit. If already deleted, leave it deleted. After `phase: integrated`, delete any remaining update branch you created from the main branch, return to the original branch and report. If evidence is missing, commits have advanced or state is ambiguous, stop. |

Lock recovery uses the resolver from the recorded base commit. It verifies the
update branch, target metadata and unchanged lock before writing:

```sh
"$COPIER_PYTHON" /path/to/saved/check-update.py refresh-profile-lock \
  --state /path/to/update.json
```

For every interruption report update, target and original branches, project
base commit, source address, old source commit, target ref and commit, current
phase and HEAD, conflicts, checks and next step. Retain unintegrated branches
for diagnosis. To undo an integrated change, use a separately reviewed revert.

## Legacy projects and interface changes

If a valid Copier baseline is missing, stop before updating. A separate explicit
migration request is required for the [legacy migration](references/migration.md).

`infra/template-update.py` uses Copier exclusions to protect project Compose
files, Dockerfile, profile manifest, lock and owned or imported files.
After a successful render it resolves the team manifest's references.
For profile-only refreshes use `make update` or `make update SCOPE=local`.
Interface 3 requires a project generated with that interface. Copier updates
`.devenv/`, the Makefile, the VS Code adapter and template skills, among
other files.

When moving from interface 1 to 2, apply the [runtime migration](references/compose-migration.md)
after rendering on the update branch. Review `make config`, the diff and the
project configuration. Even with an unchanged Dockerfile, verify `make build`
and `make up` in an isolated test project before integrating into the main branch.
