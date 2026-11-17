---
name: commit
description: Create a Git commit from already staged changes using an English Conventional Commit message, or draft that message when requested. Use for commit requests; abort if staging is empty and never stage additional changes.
---

# Commit

Commit only changes already present in the staging area. A request for a message
alone authorizes only a draft; automatic skill selection does not authorize a
commit.

## Staged-only workflow

1. Inspect the repository with `git status --short`. Check the index with
   `git diff --cached --quiet --exit-code`: exit code 0 means staging is empty,
   so abort and report that there are no staged changes. Exit code 1 means
   staged changes exist; any other exit code is an error and requires stopping.
   Stop on unresolved merge conflicts as well.
2. Read `git diff --cached --stat` and `git diff --cached` to understand the
   exact staged changes. Base the message exclusively on this diff. For partially
   staged files, only the staged version belongs in the commit.
3. Never add, remove, replace, or rearrange index entries. Do not run `git add`,
   `git reset`, `git restore --staged`, or use an alternate index to assemble a
   different commit. Leave unstaged changes and untracked files untouched.
4. Write the message according to the rules below. Before committing, recheck
   that staging is nonempty and still matches the reviewed diff. If it changed,
   stop and report the change rather than committing unreviewed content.
5. When a commit is requested, write the exact message to a temporary file
   outside the repository and run `git commit --file <message-file>` without
   path arguments. Never use `-a`, `--all`, `--include`, `--only`, `--allow-empty`,
   or `--amend`. Do not bypass hooks or push. If a hook changes the index or the
   commit fails, inspect HEAD and staging, report the result, and stop; do not
   automatically stage hook changes or retry.
6. Verify the resulting commit and its diff against the reviewed staged changes,
   and inspect the remaining index and working tree. Report the commit ID and
   any discrepancies; do not rewrite history to repair them automatically.

## Commit message rules

Use English unless the user explicitly requests another language. Follow
Conventional Commits with this structure:

    <type>[optional scope][optional !]: <description>

    <body>

    [optional footer(s)]

- Use `feat` for a new application or library feature and `fix` for a bug fix.
  Other noun types such as `docs`, `chore`, `refactor`, `style`, `test`, and
  `localize` are allowed when appropriate.
- An optional scope is a noun describing a codebase section, enclosed in
  parentheses. Follow the prefix with a colon, a space, and a short description
  of the actual changes.
- Keep lines at most 80 characters where possible, especially the subject.
- Include at least one body paragraph, separated from the subject by a blank
  line. Aim for two or three paragraphs when useful; add more only if necessary.
  Explain the changes and relevant context without inventing facts or checks.
- Separate optional footers from the body with a blank line. Each footer uses
  a word token followed by `: ` or ` #` and a value. Replace spaces in tokens
  with hyphens, except for `BREAKING CHANGE`. Values may span lines and end when
  the next valid footer token and separator appear.
- Mark breaking changes with `!` immediately before the prefix colon or with
  an uppercase `BREAKING CHANGE: <description>` footer. With `!`, the description
  must explain the breaking change and the footer may be omitted.
  `BREAKING-CHANGE` is a synonymous footer token. Conventional Commit elements
  are case-insensitive except for the uppercase breaking-change token.
- The message itself is raw text: no code fences, Markdown formatting, preamble,
  or commentary. If only a message was requested, return that text alone on
  success. For an executed commit or an abort, provide an appropriate status
  report separately from the commit message, following applicable response rules.
