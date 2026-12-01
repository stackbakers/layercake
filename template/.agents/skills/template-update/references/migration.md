# Migrate a legacy project to a verified Copier baseline

Perform this procedure only on an explicit migration request. The goal is to
establish an evidenced Copier baseline while preserving project customizations.

## Establish provenance and ownership before writing

- Apply the same tool, Git state and branch checks as for an update. Require
  a clean worktree and index, an attached HEAD and no ongoing unrelated Git
  operation. Record the original branch, main branch, base commit, old integrated
  template commit, new source, target release and its full source commit.
- Identify the actual **old template commit** using merge history, original
  generation or release evidence, or an unambiguous project record. Verify
  reachability and inspect the old tree. A like-named remote, similar files or
  an arbitrary common ancestor cannot establish provenance. For a merge,
  identify the integrated template parent commit, confirm it is reachable
  from the project's main branch with `git merge-base --is-ancestor`, and
  verify the old source checkout against that commit. From the identified main
  branch use `check-update.py legacy-base --project <root> --old-commit <full_hash>`
  to check tool and Git state, commit existence and ancestry from the current HEAD.
  Also corroborate that this commit was the template actually integrated.
- If evidence is missing, stop before changing the project. Ask the user for
  a verifiable old state and path-by-path ownership. Document the resolution
  before manual mapping. Never label current content as the old baseline or
  invent a `.copier-answers.yml` file.
- Select the new stable release explicitly, resolve it to a full commit and
  verify the pin, template interface and unchanged tag. Do not select the
  latest release automatically, enable `--trust` or fall back to a legacy merge.

## Compare three trees outside the project

1. Create private temporary directories outside both project and source.
   Export the verified old tree from the exact commit, for example with
   `git archive <old_template_commit>` in the old source checkout. Unpack
   only verified archives. Keep Git metadata and secrets out of the transfer.
2. Use the existing release tool from a verified development checkout to
   generate a **fresh rendering** of the selected release:

   ```sh
   "$COPIER_PYTHON" /path/to/development/checkout/tools/template-release.py generate \
     --source <canonical_source> --ref <release_tag> \
     --project-name <project_name> --output <new_temporary_path>
   ```

   The tool renders with Copier and verifies provenance and the file inventory.
   Compare the recorded target commit with `_source_commit` in the generated
   answers and stop if they differ. Use those answers from the actual render.
   Do not substitute a second renderer or copy `template/` directly.
   Keep the development checkout outside the legacy project. Report an
   unavailable release tool as a blocker.
3. Compare the old template, the project at its base commit and the fresh
   rendering. Record each path's ownership and disposition, including unchanged
   centrally maintained files, project-owned files, local changes or deletions,
   new upstream files, renames and disputes. Use
   `git diff --no-index <old> <project>` and `git diff --no-index <old> <new>`.
   Exit code 1 means differences exist. For an old root-level template,
   explicitly map selected runtime paths to the new render root. Old
   development files may belong to the project.
4. Treat project customizations as changes from the verified **old** state.
   Transfer compatible changes onto the fresh tree and resolve overlapping
   changes case by case. Preserve local deletions and executable modes.
   Ask for a decision when ownership is unclear. Preserve `openspec/`,
   `.agent-delivery/`, domain files, `.env`, local approvals, project-specific
   checks, `project/`, `project.mk` and provider configuration, including
   when absent from the fresh render. Avoid replacing directories with
   `rsync --delete`, a blanket copy or a reset.

## Establish the baseline and verify the next update

1. Recheck the main branch against the base commit before editing. Create a
   fresh `chore/template-migration[-N]` branch at that commit, choosing an
   unused name.
2. Transfer only the mapped files from the new baseline with reviewed project
   customizations. Copy the unmodified `.copier-answers.yml` from the real
   render and verify it against the result. Report that migration to this
   release happened now. Source, release, source commit and answers must
   match the render. Preserve existing project data.
3. Review the full diff, index, conflict markers and `.rej` files. Compare
   metadata with the temporary rendering and run the selected project checks.
   Stage only reviewed paths. After successful verification, commit the new
   baseline and customizations locally with hooks enabled. Keep the main branch
   at its base until integration is approved.
4. **Before integration**, verify an update from the migration commit to a
   subsequent release in another isolated temporary Git repository. If there is
   no subsequent release, use a local fixture source with two test tags. Never
   tag the real source repository for this test. Only in the disposable copy,
   render from the fixture address with the same answers and transfer the
   same project customizations. Never copy test metadata back to the real
   project. The trial must preserve domain files, local approvals and
   customizations and either adopt a real template change or surface its
   conflict. Rerendering the same release does not test this lifecycle.
5. If the trial update or any required check fails, keep the migration branch
   and report the findings. After success, verify the unchanged main branch,
   clean status and exact metadata. Integrate locally with `--ff-only` and
   return to the original branch. Resume interruptions using the record.
   Do not repeat the migration or render blindly. Report a changed main
   branch or ambiguous partial transfer as a blocker.

Report provenance evidence, path mapping, render release and commit,
customizations carried forward, trial and project check results, branches,
commits and remaining host steps. Real project migration, pushing, publishing
and container restarts each require the corresponding request.

## Breaking layout migration to separate repositories

Before editing, document and review the mapping for:

- The verified old source commit and release, and new template source, commit and tag.
- The existing distribution, or an explicitly chosen change of distribution.
- The old core image, replacement fixed tools and any optional personal revision.
- The old home volume name, mount target and UID/GID.
- Workspace and additional Git metadata.
- The old Engine security mode and its explicit mapping to `sandbox`, or separate
  authorization for ordinary Compose.
- Each legacy secret source, its raw `secrets.env` syntax and how duplicate keys
  will be resolved.

Preserve original sources and establish mappings from evidence. Run the existing
`legacy-base` guard on a copy of the proven baseline and compare all three trees.
Review the mapping before staging generated metadata. The project's Compose file,
Dockerfile and `project.mk` become project-owned. Materialize selected components
with their revision and hash lock, validate configuration and inspect changes.
Leave running containers and existing volumes intact. Obtain explicit decisions
for distribution, image, security, home and runtime secret changes. This
migration requires its own request.
