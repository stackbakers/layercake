# Layercake by StackBakers

[Why Layercake?](#why-layercake) · [Usage quickstart](#usage-quickstart) · [Core features](#core-features) · [Layers](#layers) · [Try two layers](#try-two-layers-together)

[Advanced features](#advanced-features) · [Development quickstart](#development-quickstart) · [Documentation](#documentation) · [License and disclaimer](#license-and-disclaimer)

**Build a development environment once. Reuse it across projects, teams and tools.**

Layercake is a Copier template for versioned development workspaces on Linux. It brings together Docker Compose, a persistent terminal, a shared project profile and reusable layers. Generate a ready-to-use Git repository in one command, then make it your own.

Layercake’s upstream is [GitLab](https://gitlab.com/devenv-template/base). The public GitHub mirror is [stackbakers/layercake](https://github.com/stackbakers/layercake). If the mirror is unavailable or missing a release tag, use the GitLab upstream.

## Why Layercake?

- **Simplify onboarding.** Give every contributor the same workspace definition, tools and services through Git.
- **Share your work.** Maintain common tooling in one profile and inherit it in several repositories. Reuse smaller, focused layers wherever they fit.
- **Keep personal preferences portable.** Add your own shell, tooling and configuration through a private, versioned profile while working on a shared project.
- **Pick up where you left off.** Reconnect to a running tmux session and retain your home directory across container recreation.
- **Adopt updates deliberately.** Pin parent and external layer revisions in a lock file, review their updates in Git and build from a committed team profile.

## Usage quickstart

Use a Linux host with Git, Make, Docker with the Compose and Buildx plugins, and Python 3.11 or newer with PyYAML (the `python3-yaml` package on Debian). Your non-root account needs access to the local Docker daemon. Docker socket access grants control of the daemon, so use trusted templates, layers and project code. The first build downloads the toolchain and base image dependencies.

### Generate a workspace

Clone Layercake from the GitLab upstream with its release tags, then generate a project in a new or empty directory outside the template checkout. Its parent directory must exist.

```sh
mkdir -p "$HOME/projects"
git clone https://gitlab.com/devenv-template/base.git "$HOME/projects/layercake"
cd "$HOME/projects/layercake"
make generate NAME=my-app OUT="$HOME/projects/my-app"
```

This selects the highest stable template tag and creates a separate Git repository with an initial commit, a workspace manifest and a lock. Set `REF=vX.Y.Z` to choose a specific existing release or `VARIANT=alpine` to start with Alpine instead of Debian.

### Start working

On the host, start from the **generated checkout**.

```sh
cd "$HOME/projects/my-app"
make config
make shell
```

`make config` validates your Compose configuration. `make shell` starts the services and opens a shell as `dev`. Run `pwd` and you should see `/workspace`. Edits there appear in the host checkout. Run `exit` to return to the host.

Run `make` for a persistent tmux session. Detach with `Ctrl-b`, then `d`, and run `make` again to reconnect. Finish with `make down` on the host to remove the containers and keep the named home volume.

### Turn your workspace into a reusable starting point

Once you have committed a project's profile and its contributions, any new project can inherit that configuration. Return to the **template checkout** to generate a child workspace.

```sh
cd "$HOME/projects/layercake"
make generate NAME=another-app OUT="$HOME/projects/another-app" PROFILE="$HOME/projects/my-app"
cd "$HOME/projects/another-app"
make config
```

The child inherits the parent's committed workspace configuration and brings its own application files. The generator pins the parent's current Git revision. For shared profiles, use a durable Git URL so the parent is available to teammates. The [generation options](docs/development.md#generating-a-workspace) cover remote sources, nested manifests and SSH access.

## Core features

| Feature | Benefit |
| --- | --- |
| Debian or Alpine base | Choose a base with Bash, tmux, Git, SSH, Node.js, Python 3 and Docker tooling included. |
| Docker Compose | Describe additional services, networking and dependencies alongside your code. |
| Development shell and tmux | Use your normal terminal locally or reconnect to a workspace over SSH. |
| Persistent home directory | Retain installed user tools, shell history and application settings when recreating containers. |
| Host checkout mounted at `/workspace` | Edit with host tools or inside the container and see the same project files. |
| Versioned workspace profiles | Share a common configuration and pin external Git dependencies in `workspace.lock`. |

Every generated project comes with its own [README](template/README.md) and [workspace guide](template/docs/workspace.md). The host Make targets cover starting, building, rebuilding, validating and stopping a workspace.

## Layers

A profile can inherit a parent and assemble an ordered list of layers. Each layer can bring a Dockerfile, Compose fragment or mounts. Ancestors are applied first, followed by the child's layers and contributions. External layers can be reused directly from Git, with their commits pinned in the workspace lock.

Think of a team toolchain, shared service definitions and your preferred terminal configuration as separate reusable pieces. Add the pieces a project needs, and derive private profiles when developers want different personal configurations.

### Try two layers together

| Layer | Contribution |
| --- | --- |
| [JSON tools](examples/layers/json-tools/) | Installs `jq` in the workspace image on Debian or Alpine. |
| [Sample data](examples/layers/sample-data/) | Mounts a synthetic stationery catalog at `/opt/sample-data` as read-only. |

From the host, copy the examples into the `my-app` checkout created above.

```sh
cd "$HOME/projects/my-app"
mkdir -p layers
cp -R "$HOME/projects/layercake/examples/layers/json-tools" layers/
cp -R "$HOME/projects/layercake/examples/layers/sample-data" layers/
```

Replace `layers: []` in the project's `workspace.yaml` with these entries, keeping the rest of the manifest, including its `contributes` section.

```yaml
layers:
  - id: json-tools
    contributes:
      context: ./layers/json-tools
      dockerfile: ./layers/json-tools/Dockerfile
  - id: sample-data
    contributes:
      mounts:
        /opt/sample-data: ./layers/sample-data/fixtures
```

Validate and apply the configuration, then open a workspace shell.

```sh
make config
make up
make shell
```

Inside the workspace, query the catalog.

```sh
jq -r '.[] | select(.in_stock) | .name' /opt/sample-data/catalog.json
```

You should see two items in stock.

```text
Notebook
Pencil
```

The package layer supplies the query tool, and the data layer supplies the catalog. Run `exit` to return to the host, then commit `layers/`, `workspace.yaml` and `workspace.lock` to share this stack with your team.

Explore [Git-backed layers and more worked examples](docs/examples.md), including tmux defaults, a US locale and dotfiles. Each sample can become part of a reusable profile.

## Advanced features

- **Private profiles.** Keep personal settings in a separate repository and select the profile locally while preserving the agreed team stack. See [profile selection](template/docs/workspace.md#select-a-private-profile).
- **VS Code Dev Containers.** Use **Reopen in Container** to work in the same workspace from the editor, including your configured shell.
- **Host integrations.** Forward an SSH agent across sessions, use X11 or XWayland applications, pass runtime secrets through an ignored file and use Docker from inside the workspace. On supported hosts, KVM is available for [QEMU virtual machines](template/docs/workspace.md#host-integrations).
- **Agent workflows.** Generated workspaces include agent skills for project reviews, template updates and VM provisioning. The separate [Agent Skills by StackBakers](https://gitlab.com/jochen.keil/agent-skills) project provides additional optional skills, with a project-local `commit` installation example. Supported Linux hosts can enable [Bubblewrap for the Codex sandbox](template/docs/workspace.md#bubblewrap-and-the-codex-sandbox).
- **Updates and releases.** Lock profile revisions, update inherited template files with Copier and produce release archives with commit provenance and SHA-256 checksums. See [updates and team releases](template/docs/workspace.md#updates-and-team-releases).

## Development quickstart

Report issues and submit changes to the [GitLab upstream](https://gitlab.com/devenv-template/base). Work in the template checkout. The toolchain image supplies the pinned Copier and Python dependencies.

```sh
cd "$HOME/projects/layercake"
make bootstrap
make check
```

Edit `template/` for generated project files, `copier.yml` for generation questions and `tools/` for generation and release handling. Run `make check` again to exercise the Python suite, including Copier render and update tests, and verify shell syntax.

On a local Docker host, use `make acceptance` to exercise the working tree in a generated workspace. Choose the VM or sandbox acceptance target when changing those features. See the [development guide](docs/development.md) for generation inputs, test requirements and release bundles.

## Documentation

| Task | Guide |
| --- | --- |
| Generate a workspace or change its parent | [Generation options](docs/development.md#generating-a-workspace) |
| Run a workspace, customize profiles, update locks or release an app | [Workspace guide](template/docs/workspace.md) |
| Install tools, seed dotfiles or reuse layers | [Worked examples](docs/examples.md) and [example files](examples/) |
| Adopt the bulk update skill from an older checkout | [Bulk update upgrade guide](docs/development.md#adopting-bulk-template-update) |
| Maintain and test the template or package a tagged version | [Development guide](docs/development.md) |
| Trace imported commits and tags | [Repository history](docs/history.md) and [provenance records](PROVENANCE.json) |
| Read change proposals, requirements and acceptance records | [OpenSpec changes](openspec/changes/) |

## License and disclaimer

Project-authored material is licensed under the GNU Affero General Public License, version 3 only (`AGPL-3.0-only`). Under section 13, if you modify the program and your version supports remote network interaction, it must prominently offer users interacting with it remotely a way to obtain its Corresponding Source at no charge. The Moby-derived sandbox profiles retain their Apache-2.0 notices. See the [project license](LICENSE), [sandbox license](template/.devenv/sandbox/LICENSE) and [upstream source records](template/.devenv/sandbox/SOURCES.json).

This software was created with AI. It is provided without warranty, and liability for damages is excluded to the fullest extent permitted by applicable law. See the [full disclaimer](DISCLAIMER.md).
