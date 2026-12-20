---
name: project-review
description: Review contributions in a project generated with Layercake using the installed review-agent, including local edits inside inherited files. Accepts the current working tree, a commit, or a base branch.
---

# Review project contributions

Use `$project-review` for the working tree, `$project-review commit HEAD~1` for one commit,
or `$project-review branch main` for committed and tracked working changes since the merge base
with the selected branch. Read the project's applicable
`AGENTS.md` files. Use independently trusted installations of the Python interpreter with the
pinned Copier version and of `review-scope.py`. Both belong outside the project. Use the
[bootstrap instructions](references/installation.md) if needed.
Report a blocked review if you cannot establish that trust independently of the project.

1. Run `python -I -B <script> prepare --project <absolute-project-root>`. Add `--commit <revision>`
   or `--branch <name>` for an explicit target. The helper verifies the recorded render and
   writes the captured scope and patch to a private temporary directory outside the project.
   Report `blocked` and its reason, `empty` as an empty project diff, or `incomplete` with
   the named coverage gaps. For these statuses the helper omits a delegated target.
2. For `ready`, resolve the installed `review-agent/SKILL.md` using the session's skill catalog.
   If needed, look in the configured agent skill directories outside the project, including
   `$CODEX_HOME/skills` and its `.system` directory. Run
   `python -I -B <script> handoff --scope <report> --reviewer <resolved-SKILL.md>`. Omit
   `--reviewer` if the skill is missing. Report an incomplete review when the skill or delegation
   is unavailable.
3. Delegate a **fresh read-only reviewer** with the installed skill path, `scope.json`,
   `scope.patch`, original endpoint IDs, and the project's context. Ask it to follow the
   installed skill's custom-target workflow and inspect every scoped change. In the patch, `-`
   and `+` carry eligible lines in their original coordinates. Equal context rows show
   `old:new` coordinates. Gaps and omitted lines are outside the target. Read historical
   source and tests from the captured Git objects. For the working-tree side of a default or
   branch review, read surrounding files and use the captured patch if a live file differs. Findings must
   describe regressions attributable to the supplied contribution and cite an overlapping old
   or new location. Use the old side for a removal. The reviewer must preserve the project
   worktree, index, and refs. Run project code only when execution is authorized and can
   preserve that state.
4. Capture the reviewer's findings and assessment as JSON in the private directory. Use
   `findings` (a list of objects with `priority`, `title`, `explanation`, `path`, `side` of `old`
   or `new`, and inclusive integer `start` and `end`). For a finding about a scoped file operation
   without a line location, use `side: "metadata"` and null `start` and `end`. Also include
   `assessment` (a string) and optional `gaps` (a list of strings). Run
   `python -I -B <script> finish --scope <report> --result <result>`.
   If delegation failed or was interrupted, omit `--result` and report the incomplete review
   with the failure. Do not substitute your own assessment for the reviewer's work.
5. Return the reviewer's findings and priorities, assessment, and material scope or test gaps.
   If `working_tree_changed` is true, identify the result as a review of the captured diff and
   report that the working tree changed afterward. Clean up the private review directory
   after reporting.
