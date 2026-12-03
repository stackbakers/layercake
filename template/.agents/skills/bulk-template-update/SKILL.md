---
name: bulk-template-update
description: Update an ordered list of generated Git checkouts using each checkout's own template-update skill in a separate Codex session. Use for multiple explicit repository paths and continue past blockers in independent repositories.
---

# Update several generated repositories

Use the repository roots supplied by the user in their given order. Resolve
relative paths from the user's invocation directory. Pass each path as its own
argument, quoting paths with spaces. The helper requires Python 3.11+, Git and
a working Codex CLI. Run it from the invocation directory with the script path
resolved relative to this skill.

```sh
python3 /path/to/bulk-template-update/scripts/bulk-template-update.py -- \
  ./first-project "/path/to/second project"
```

The helper preflights every path before launching workers. Repeated aliases
are skipped. Overlapping checkouts and checkouts with shared Git metadata
are blocked. Each independent root gets a fresh session in order. The
session follows its target's installed `template-update` skill and project
rules, keeps its own external update record, and returns before the next
worker starts. A batch supplies no extra approval for publishing, deployment
or privileged operations. Use each repository's own approval process.

Read the ordered JSON report for each input's outcome, evidence and recovery
directory. Exit status 1 means at least one entry is blocked. Other eligible
entries can still have completed. Report the reason and saved state for each
blocker. Preserve the private state directory for recovery.

For an interrupted update, consult the specific target's `template-update`
recovery instructions with its saved checker and `update.json`. Confirm that
any interrupted worker has stopped before launching another worker or retrying
that checkout. Use the existing update record to decide how to resume.

## Worker evidence

For an update, record a unique list of required check names as
`required_checks` in `update.json` before running the checks. Include the
single-project checker review. Record their outcomes and any optional check
outcomes as `check_results` in the same file. Each entry has a `name`, a
`result` of `passed`, `failed` or `skipped`, and a boolean `required`.
The final response repeats these entries in `checks`. The update state also
retains the plan's original branch and commit, and the worker returns to
that branch before reporting success.
