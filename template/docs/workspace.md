# Workspace guide

Run the following Make targets on the host from the generated project root. For first-time setup, see the [workspace quickstart](../README.md).

## Commands and terminal

| Command | Result |
| --- | --- |
| `make` or `make mux` | Starts the selected services if necessary and attaches to the configured multiplexer. |
| `make shell` | Opens the configured shell as `dev` in the project directory. |
| `make up` | Builds or pulls images and applies changes to the selected services. |
| `make build` | Builds the selected development image with the cache. |
| `make rebuild` | Pulls base images and rebuilds without the build cache. Follow with `make up` to use the result. |
| `make config` | Validates the effective Compose configuration. |
| `make stop` | Stops the containers. |
| `make down` | Removes the containers. The named home volume persists. |

Shell and multiplexer entry reconnect directly when the services are already running. The defaults are Bash and tmux. Detach from tmux with `Ctrl-b`, then `d`, or from Screen with `Ctrl-a`, then `d`. Reattach with `make mux`. In VS Code, **Reopen in Container** starts the services through `make editor` and uses the profile's shell for the integrated terminal.

Terminal entry defaults to `TERM=xterm-256color` and inherits `COLORTERM`. With matching terminfo data in the image, run `DEVENV_TERM="$TERM" make mux` to pass through the host terminal type. Both base images use `LANG=C.UTF-8`. A layer can install another locale. `LANG` supplies the default locale and `LC_ALL` overrides individual categories.

## Profiles and layers

A profile's `workspace.yaml` describes its stack. Its `workspace.lock` pins the direct parent and external layer commits. Commit the manifest and lock together in the owning repository. Each profile may inherit one parent and add multiple layers. The resolver visits ancestors first, then applies each profile's layers in order. Later explicit shell and multiplexer settings take effect from that point onward.

### Select a private profile

Generate a child profile from the team repository using the template's `make generate` with `NAME`, `OUT` and `PROFILE`. Keep private settings in its own versioned repository. In the **app checkout**, point to the directory containing the private profile:

```sh
mkdir -p .local
printf '%s\n' "$HOME/projects/my-private-profile" > .local/workspace-path
make up
```

The pointer accepts an absolute path or a path starting with `~/`. The selected manifest's locked ancestry must include the team profile. Alternatively, place a private manifest and lock in `.local/workspace/`. With neither selection present, the app uses the team profile. Change the selection and run `make up` to switch.

### Declare contributions

The following example inherits a team profile. It adds a toolchain from another repository and mounts a local directory. Its toolchain must install Zsh and Screen.

```yaml
version: 1
parent:
  source: ssh://git@example.org/team/app.git
  branch: main
layers:
  - id: toolchain
    source: ssh://git@example.org/infra/toolchain.git
    major: 2
    manifest: layer.yaml
  - id: team-defaults
    contributes:
      mounts:
        /opt/team: ./fixtures
shell: /bin/zsh
multiplexer: screen
```

Choose exactly one revision selector per Git reference: a full `commit`, a `branch`, or a `major` version of stable tags. A parent defaults to `workspace.yaml`. An external layer can supply a `layer.yaml` with `version: 1` and `contributes`. A `manifest` path is relative to the repository root. Contribution paths are relative to the declaring manifest. Separate profile manifests in one repository have separate adjacent locks.

| Contribution | Use |
| --- | --- |
| `dockerfile` | Extend the previous build stage with a Dockerfile beginning with `FROM base`. The generated profile already declares its project Dockerfile. |
| `context` | Select a build context within the Git tree. |
| `compose` | Add a Compose fragment. Paths in the fragment resolve from its directory. The generated profile includes the project's `compose.yaml`. |
| `mounts` | Map container targets to sources. For conflicting sources, select the winning layer ID in `conflicts.mounts`. Address a target on another service as `service:/target`. Set the profile's `id` to give its own contributions a stable name. |

Publish a service with `ports: ["8080"]` to allocate a free host port. Use `docker compose -f .local/compose.json port SERVICE 8080` to read it. A fixed host address, protocol and port are shared across the daemon. Services removed from a selection release their ports and retain their named volumes. Writable mounts sourced from pinned Git trees use separate working copies per checkout and revision.

Compose resolves interpolated `include` and `extends.file` paths. Included files use their own interpolation environment. Layer-level `!reset` and `!override` affect earlier contributions. Inside an include, they apply to its group of files. Workspace and manifest mounts are applied separately. For `command` and `entrypoint`, omission inherits the previous layer, `null` selects the image default and `[]` clears the value. Layers can reference named volumes, networks, configs and secrets from other layers and includes.

The generated `.local/compose.json` can contain interpolated environment values, build arguments and commands. It has mode `0600`. Git and the supplied build contexts exclude `.local/`.

A Dockerfile can copy dotfiles to `/home/dev` or install configuration tools. Docker seeds an empty home volume from the image. Apply subsequent changes to an existing home from `make shell`. A layer can also install an executable startup hook at `/usr/local/bin/devenv-home`.

## Updates and team releases

**Profile revisions.** To resolve a new parent or layer commit, run one of these commands, review the revisions and commit the updated lock in the owning repository:

```sh
make update                               # team profile in the current checkout
make update SCOPE=local                   # selected private profile
make update SCOPE=local LAYER=toolchain    # one direct external layer
```

Each child adopts its parent's new commit through its own update. Normal builds and rebuilds use existing locks.

**Template files.** Use the [template-update skill](../.agents/skills/template-update/SKILL.md) with Copier 9.19.1 in each generated checkout to update its own `.devenv/`, skills and other template-managed files. The skill describes the update branch, team lock resolution, review and how to resume an interrupted update. After integration, run `make up` on the host.

**Team build or project release.** From the app checkout, run:

```sh
make build SCOPE=team
make release OUT=../team-release
```

Both commands use the manifest and lock from the app's committed `HEAD`. Local profile selection, uncommitted changes and home contents are excluded. The release writes an app archive, a provenance manifest identifying the app commit and source revisions, and SHA-256 checksums. Choose a new or empty output directory with an existing parent.

## Host integrations

- **SSH.** Workspace startup and terminal or editor entry accept the host socket in `SSH_AUTH_SOCK`. For example, reconnect with `ssh -A -t dev-host 'cd prj/myproject && make mux'`. The checkout shares the most recently accepted reachable agent across its running panes. Entry without a reachable agent preserves the previous selection. Use `ssh-add -l` in an existing pane to list identities.
  - For a nested runner, set `DEVENV_SSH_AGENT_RUNTIME_DIR` to an existing absolute directory outside the checkout that the runner and Docker daemon see at the same path. Use the same setting for all commands in that checkout. By default the relay uses a private checkout directory under `/tmp`.
  - After adopting this mount layout, schedule a one-time `make down` followed by `make up` for existing containers. The recreation ends their current sessions.
  - To forward SSH during an image build, use Compose `build.ssh: [default]` together with a BuildKit SSH mount in the Dockerfile.
- **X11 and XWayland.** A local display requires `DISPLAY`, its socket and `xauth`. The workspace forwards the matching Xauthority cookie. For `ssh -X` on Linux, a Compose contribution with `network_mode: host` allows `make mux` and `make shell` to use the current SSH display and cookie per session. The editor uses the local desktop display.
- **Secrets.** Supply runtime tokens in the ignored `secrets.env`. Use [secrets.env.example](../secrets.env.example) as the starting point.
- **Docker and KVM.** Startup mounts the local Docker socket and `/dev/kvm` when available and forwards their group IDs. Processes with socket access can control the host daemon. Set `DEVENV_DOCKER_SOCKET` to select another socket or explicitly set it to an empty value to disable forwarding.
- **Virtual machines.** On an x86-64 Linux host, the [provision-vm skill](../.agents/skills/provision-vm/SKILL.md) starts sibling QEMU containers. Invoke `$provision-vm` with the desired OS and optional release or desktop. The workflow selects boot media and resources and verifies guest access. Operator VMs retain their disks. Automated tests use temporary VMs and clean them up.

## Bubblewrap and the Codex sandbox

Both base images contain Bubblewrap. Workspace sandboxing requires an amd64 Linux host, local rootful Docker, seccomp, AppArmor with ABI 4, and usable user namespaces. To enable it, a host administrator can review and run the supplied installer **on the Docker host** from a generated checkout:

```sh
sudo sh .devenv/sandbox/install-host.sh
```

The installer writes and loads `/etc/apparmor.d/devenv-agent-delivery-v1`. The `dev` service then uses that enforced profile, the supplied seccomp policy and the daemon's path masks outside `/proc`. This lets Bubblewrap mount procfs in a new PID namespace. Other Compose services use their own security settings.

The default mode, `auto`, detects the enforced profile using the kernel listing when readable or the installed matching profile file otherwise. A caller in another container may have access to the daemon socket but lack visibility of the host profile file. After host installation, select the mode in that checkout:

```sh
mkdir -p .local
printf '%s\n' on > .local/sandbox
make up
```

`DEVENV_SANDBOX` overrides the file for a single invocation. Use `on` to require sandbox support, `auto` for detection or `off` for the normal Docker configuration. Run `make up` after changing the selection. Shell, multiplexer and editor entry use it when starting the workspace.

Run `make shell`, then test as `dev`:

```sh
bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / --dev /dev --proc /proc -- /bin/true
codex sandbox -- /bin/true
```

The second command requires Codex CLI installed in a profile or the persistent home. Both checks run locally without calling a model. For AppArmor errors, check the loaded host profile. For Bubblewrap errors, check `make up` output and host user namespace settings. VS Code checks the actual container on start and attach. If **Rebuild Container** recreates it through Compose and the check fails, run `make down` and `make up` on the host, then **Reopen in Container**. This preserves the home volume.
