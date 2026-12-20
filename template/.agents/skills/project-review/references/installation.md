# Establish the review tool installation

Use a trusted local installation outside the project if one is already available. It must
contain the `project-review` package, `template-update` checker and workspace profile resolver
from the same Layercake release, at their original relative paths. For a trusted Layercake
source checkout, those paths are under `template/`. For a verified, unpacked Layercake release
bundle, they are at the bundle root. Use the skill instructions from that installation.

To extract the tools on demand, obtain the Layercake source address, stable release tag and
full release commit from a trusted source independent of the project under review. The current
upstream is `https://gitlab.com/devenv-template/base.git`. The intended GitHub mirror is
`https://github.com/stackbakers/layercake`. Use the upstream or an independently trusted mirror.
The release must include `project-review`. The project’s Copier metadata identifies the
baseline to compare and cannot establish trust in executable tools.

With `review_source`, `review_tag`, `review_commit` and `review_project` set to the independently
established values and the absolute project root, run the following from outside the project.
Use a private `review_tools` directory outside the project and its Git metadata.

```sh
review_tools=$(mktemp -d /tmp/base-review-tools.XXXXXXXX)
git clone --mirror -- "$review_source" "$review_tools/source.git"
actual=$(git --no-replace-objects -C "$review_tools/source.git" rev-parse --verify "refs/tags/$review_tag^{commit}")
test "$actual" = "$review_commit" &&
  git --no-replace-objects -C "$review_tools/source.git" archive -o "$review_tools/tools.tar" "$review_commit" \
    template/.agents/skills/project-review \
    template/.agents/skills/template-update/scripts/check-update.py \
    template/.devenv/workspace_profiles.py &&
  tar -xf "$review_tools/tools.tar" -C "$review_tools"
```

Continue only after the tag resolves to the independently obtained full commit and the
extraction succeeds. The tool entry point is then
`$review_tools/template/.agents/skills/project-review/scripts/review-scope.py`. Use that same
entry point and the pinned Copier Python from a trusted environment outside the project for
every review command. Invoke Python with `-I -B`. Use
`--project "$review_project"` for preparation. The `review-agent` must also come from the trusted
agent installation. Dispose of the temporary extraction after the review.
