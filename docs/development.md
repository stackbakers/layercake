# Developing and releasing the template

Run these commands in the template repository. The [quickstarts](../README.md) cover the normal generation and development workflow.

## Generating a workspace

`make generate` builds the toolchain image, renders a release through Copier, resolves the workspace lock and commits the initial tree. For example, generate a team profile, then an application that inherits it:

```sh
mkdir -p "$HOME/projects"
make generate NAME=team OUT="$HOME/projects/team"
make generate NAME=my-app OUT="$HOME/projects/my-app" PROFILE="$HOME/projects/team"
```

| Input | Meaning |
| --- | --- |
| `NAME` | Required Compose project name. Use lowercase letters, digits, underscores and hyphens. Start with a letter or digit. |
| `OUT` | Required new or empty directory with an existing parent, outside the template checkout and source repositories. |
| `SOURCE` | Template Git checkout or Git URL. Defaults to this checkout. |
| `REF` | Stable template tag in `vMAJOR.MINOR.PATCH` format. Generation defaults to the numerically highest stable tag. |
| `VARIANT` | `debian` (default) or `alpine`. |
| `PROFILE` | Parent Git source, optionally followed by `#path/to/workspace.yaml`. Pins the default branch's current revision. Any generated project can serve as a parent. |
| `PROFILE_ROOTS` | Additional local source directories needed to resolve references. Separate multiple roots with newlines. The toolchain mounts them read-only. |
| `PROFILE_SSH=1` | Expose the SSH agent for nested SSH sources in a local profile. SSH sources require a running agent and verified host keys in `$HOME/.ssh/known_hosts`. |

For portable profiles, use a durable Git URL or keep relative checkouts in the same layout on each machine. For examples of manifests and locks, see the [workspace guide](../template/docs/workspace.md#profiles-and-layers).

### Rendering directly with Copier

With Copier 9.19.1 installed, set `ref` to an existing stable tag. From the template checkout, render into a fresh sibling directory, initialize Git, resolve the lock and commit the project. Set your Git author identity before committing.

```sh
ref=vX.Y.Z
copier copy --defaults --vcs-ref "$ref" -d project_name=my-app "$PWD" ../my-app
git -C ../my-app init -b main
make -C ../my-app update
git -C ../my-app add .
git -C ../my-app commit -m "Initialize workspace"
```

For a child profile, add `-d profile_source=GIT_SOURCE` and optionally `-d profile_manifest=path/to/workspace.yaml` to the Copier invocation. Version the resulting `.copier-answers.yml`, `workspace.yaml` and `workspace.lock` with the project.

## Tests

| Target | What it exercises |
| --- | --- |
| `make bootstrap` | Builds the toolchain defined in [tools/toolchain.Dockerfile](../tools/toolchain.Dockerfile). The ordinary targets also build it as needed. |
| `make test` | Runs the Python suite in the toolchain, including actual Copier and Git operations in temporary directories. |
| `make check` | Runs the same suite plus shell syntax checks. |
| `make acceptance` | Builds and runs the working tree as a workspace against a local Docker daemon. Exercises runtime integrations, including SSH, X11 and published ports. |
| `make acceptance-vm` | Boots the QEMU image's Alpine fixture in a generated workspace, checks the console and cleans up the test VM. Requires KVM, TUN, `NET_ADMIN`, two vCPUs, 4 GiB RAM, a growing 64 GiB disk and a dynamic local console port. |
| `make acceptance-sandbox` | Exercises Bubblewrap and Codex through the normal workspace entry points. Requires a supported host with the [AppArmor profile loaded](../template/docs/workspace.md#bubblewrap-and-the-codex-sandbox). The test installs its pinned Codex CLI and runs local sandbox commands without a model call. |

The acceptance runner uses the local Docker socket and host networking. A temporary volume keeps the checkout, SSH agent and X11 socket at paths the daemon can mount. The toolchain supplies Xvfb, xauth and xdpyinfo. Set `ACCEPTANCE_DOCKER_HOST` to select the address used to reach published test ports.

The generator always reads a *tagged* source. To exercise uncommitted changes, use the tests or acceptance targets above.

### GitLab CI

The pipeline runs the Python suite, shell syntax checks and strict OpenSpec validation for merge requests, branches and tags. The Python job uses Compose to validate configuration and runs as an unprivileged user in an isolated job container. It needs no Docker daemon. The checkout includes historical tags for the migration tests.

The four live jobs run when `DEVENV_LIVE_TESTS=1` is set as a protected GitLab project variable and the ref is protected. They cover the opt-in toolchain Docker suite and all three acceptance targets. Use a protected, project-specific Linux amd64 shell runner tagged `devenv-live` on a dedicated host. The jobs run serially against its local daemon. Leave the variable unset until the runner is ready.

The runner account needs Git, Make, Python 3.11 or newer with `venv`, and access to a local rootful Docker Engine with Compose and Buildx. Docker socket access grants control of the host. Restrict the runner to trusted project code and keep it off shared development or production hosts. The daemon must support host networking, local bind mounts and volume subpaths. Provision KVM, TUN and the VM capacity listed above. Load the workspace AppArmor profile in enforce mode, enable seccomp and make the required registries, package repositories and VM download sources reachable from the host.

Run the Docker toolchain tests locally from a non-root Python environment with the development requirements installed. The Docker daemon must see the same checkout and temporary paths as the test process.

```sh
TOOLCHAIN_DOCKER_TESTS=1 python3 -m unittest -v tests.test_template_toolchain.ToolchainDockerTests
```

## Packaging a template release

From the template checkout, set `ref` to the existing release tag you want to package:

```sh
ref=vX.Y.Z
mkdir -p "$HOME/releases"
make release NAME=my-app REF="$ref" OUT="$HOME/releases/my-app-$ref"
(cd "$HOME/releases/my-app-$ref" && sha256sum -c "my-app-$ref.sha256")
```

The new or empty output directory receives a rendered project archive, a manifest identifying the tag, source commit, Copier version and file inventory, and a checksum file covering both outputs. `SOURCE` and `VARIANT` work as for generation. The command creates a local bundle. For a release of an existing generated app, use the [team release instructions](../template/docs/workspace.md#updates-and-team-releases).

### Adopting bulk template update

An installed checker from before the first `bulk-template-update` release
treats the new skill as project-owned. Follow
the project's installed `template-update` skill to pin the release and save
the verified plan in a private directory outside the project. Read the
[first-adoption instructions](../template/.agents/skills/template-update/SKILL.md#first-adoption-of-template-skills)
from the verified template source release.

Before switching branches or rendering, extract
`template/.agents/skills/template-update/scripts/check-update.py` from the exact
target commit in the verified source clone. Run the extracted checker with
`preflight-bulk-template-update --state /private/path/update.json` using the
Copier Python environment. If the release also first delivers
`project-review`, run `preflight-project-review` on the same saved state.
A collision requires resolving ownership of the existing path before updating.
For a clear first adoption, keep the installed checker for recovery, use the
installed updater to render once, and use the extracted checker for inspection
and review through integration.

If Copier already rendered the update, keep the saved state and existing
update branch. Use the extracted checker to inspect and review that render,
then follow the installed skill's interrupted-update procedure. A successful
review verifies the installed package against the pinned Copier release.
