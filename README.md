# devenv-template

Create a Git repository with a Docker Compose development environment, a shell and a persistent home directory. A team can share one workspace configuration and individual developers can extend it with private profiles. Debian, Bash and tmux are the defaults.

## Usage quickstart

Use a Linux host with Git, Make, Docker with the Compose and Buildx plugins, and Python 3.11 or newer with PyYAML (the `python3-yaml` package on Debian). Your non-root user account needs access to the local Docker daemon. The first build downloads the toolchain and base image dependencies.

1. Clone the template with its release tags. Pick a new or empty destination outside the template checkout. Its parent directory must exist.

   ```sh
   git clone https://gitlab.com/devenv-template/base.git devenv-template
   cd devenv-template
   mkdir -p "$HOME/projects"
   make generate NAME=my-app OUT="$HOME/projects/my-app"
   ```

   The generator uses the highest stable template tag and creates a separate Git repository. Its first commit records the template version, workspace manifest and lock. Add `REF=vX.Y.Z` to select a specific release or `VARIANT=alpine` to select Alpine.

2. Open the workspace from the generated checkout.

   ```sh
   cd "$HOME/projects/my-app"
   make config
   make shell
   ```

   `make shell` starts the services and opens a shell as `dev` in `/workspace`. Run `pwd` to verify the mount. Edits there appear in the host checkout. Run `exit` to return to the host.

3. Run `make` on the host for a persistent tmux session. Detach with `Ctrl-b`, then `d`. Run `make` to reattach. When finished, run `make down` on the host to remove the containers. The named home volume survives.

For a team parent, private profile, custom shell, editor or sandbox, see [generation options](docs/development.md#generating-a-workspace) and the [workspace guide](template/docs/workspace.md). Generated projects include their own [README](template/README.md) and workspace guide.

## Development quickstart

1. Start in the **template checkout** from step 1 above. Use the same Linux tools. The toolchain image supplies the pinned Copier and Python dependencies. Build it and run the initial checks.

   ```sh
   cd /path/to/devenv-template
   make bootstrap
   make check
   ```

2. Edit `template/` to change generated projects, `copier.yml` to change the questions, or `tools/` to change generation and release handling. Run `make check` again. It runs the Python tests, including Copier render and update tests, and checks shell syntax.

3. On a local Docker host, run `make acceptance` to exercise the working tree in a generated workspace. Choose the VM or sandbox acceptance target when changing those features. For a tagged release, use the usage quickstart to try the resulting project.

See the [development guide](docs/development.md) for generation inputs, test requirements and release bundles.

## Documentation

| Task | Guide |
| --- | --- |
| Adopt the bulk update skill from an older checkout | [Bulk update upgrade guide](docs/development.md#adopting-bulk-template-update) |
| Run a workspace, customize profiles, update locks or release an app | [Workspace guide](template/docs/workspace.md) |
| Install tools, seed dotfiles or reuse a layer | [Worked examples](docs/examples.md) |
| Maintain and test the template or package a tagged version | [Development guide](docs/development.md) |
| Trace imported commits and tags | [Repository history](docs/history.md) and [provenance records](PROVENANCE.json) |
| Read change proposals, requirements and acceptance records | [OpenSpec changes](openspec/changes/) |

## License and disclaimer

Project-authored material is licensed under the GNU Affero General Public License, version 3 only (`AGPL-3.0-only`). Under section 13, if you modify the program and your version supports remote network interaction, it must prominently offer users interacting with it remotely a way to obtain its Corresponding Source at no charge. The Moby-derived sandbox profiles retain their Apache-2.0 notices. See the [project license](LICENSE), [sandbox license](template/.devenv/sandbox/LICENSE) and [upstream source records](template/.devenv/sandbox/SOURCES.json).

This software was created with AI. It is provided without warranty, and liability for damages is excluded to the fullest extent permitted by applicable law. See the [full disclaimer](DISCLAIMER.md).
