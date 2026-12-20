# Development workspace

This workspace was generated with Layercake by StackBakers. The checkout contains the project and its Docker Compose development environment. The project is mounted at `/workspace` and the `dev` user's home persists in a named volume.

## Quickstart

On a Linux host, install Git, Make, Docker with the Compose and Buildx plugins, and Python 3.11 or newer with PyYAML (for example, Debian's `python3-yaml`). Use a non-root account with access to the local Docker daemon. From the root of this checkout, run:

```sh
make config
make shell
```

The first command validates the configuration. The second starts the services and opens the configured shell. Run `pwd` to check that you are in `/workspace`. Files you edit there appear in the host checkout. Type `exit` to return to the host.

For a persistent session, run `make`. With the default tmux profile, press `Ctrl-b`, then `d` to detach. Run `make` again to reconnect. In VS Code with the Dev Containers extension, use **Reopen in Container**. After editing a Dockerfile or service, run `make up` on the host. Run `make down` to remove containers and keep the home volume.

## Workspace guide

- [Daily commands, terminal and editor](docs/workspace.md#commands-and-terminal)
- [Profiles and layers](docs/workspace.md#profiles-and-layers)
- [Updates and team releases](docs/workspace.md#updates-and-team-releases)
- [SSH, displays, secrets and VMs](docs/workspace.md#host-integrations)
- [Bubblewrap and the Codex sandbox](docs/workspace.md#bubblewrap-and-the-codex-sandbox)

## License and disclaimer

The template software was created with AI and is licensed under `AGPL-3.0-only`. Section 13 requires a modified version that supports remote network interaction to prominently offer its remote users access to its Corresponding Source at no charge. The Moby-derived sandbox profiles retain their Apache-2.0 notices. See the [project license](LICENSE), [sandbox license](.devenv/sandbox/LICENSE) and [upstream source records](.devenv/sandbox/SOURCES.json).

The software is provided without warranty, and liability for damages is excluded to the fullest extent permitted by applicable law. See the [full disclaimer](DISCLAIMER.md).
