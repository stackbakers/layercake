# Worked examples

Start with a [generated workspace](../README.md#usage-quickstart). Run Make targets in that checkout. The sample files linked below live in the template repository.

## Combine layers from Git

The [Layercake walkthrough](../README.md#try-two-layers-together) demonstrates a package layer and a read-only mount layer. Copying their files into an app is a good starting point for experimentation. To share the same layers across projects, reference their committed manifests from Git.

- [JSON tools manifest](../examples/layers/json-tools/layer.yaml) and [Dockerfile](../examples/layers/json-tools/Dockerfile). The installation supports Debian and Alpine.
- [Sample data manifest](../examples/layers/sample-data/layer.yaml) and [catalog](../examples/layers/sample-data/fixtures/catalog.json). The fixture uses synthetic data and the mount defaults to read-only.

With the template and app in sibling checkouts (`layercake` and `my-app`), add the following entries to the app's `workspace.yaml` in place of `layers: []`. If you already tried the walkthrough, replace those two entries and keep any other layers and the project's `contributes` section.

```yaml
layers:
  - id: json-tools
    source: ../layercake
    manifest: examples/layers/json-tools/layer.yaml
    branch: main
  - id: sample-data
    source: ../layercake
    manifest: examples/layers/sample-data/layer.yaml
    branch: main
```

The `source` path is relative to the app manifest. The `manifest` paths are relative to the root of the source Git repository, and each manifest's contribution paths are relative to its own directory. The source branch must contain the committed example files. For other checkout layouts use the appropriate relative or absolute path. To distribute the layers to your team, use an accessible Git URL containing those manifests. A relative local path relies on the same checkout layout on each developer's machine.

Validate and apply the updated configuration from the app checkout.

```sh
make update
make config
make up
make shell
```

Inside the shell, `jq -r '.[] | select(.in_stock) | .name' /opt/sample-data/catalog.json` should print `Notebook` and `Pencil`, one per line. Type `exit` to return to the host.

Review and commit `workspace.yaml` and `workspace.lock` in the app. If you switched from the copied examples, you can remove their now-unused local directories. The lock pins the exact Git commits for both layers. Run `make update` again when you want to adopt the current branch revisions, then review and commit the lock changes and run `make up`. For each Git reference, choose a `branch`, a full `commit` or a stable release `major`. Normal builds use the locked revisions. See [profiles and layers](../template/docs/workspace.md#profiles-and-layers) for all supported contributions and conflict-resolution options.

## Share a model policy

The generated `AGENTS.md` supports provider-independent model selection. To use the optional [GPT model policy](../examples/layers/gpt-model-policy/model-policy.md), add its [layer manifest](../examples/layers/gpt-model-policy/layer.yaml) to the app's `workspace.yaml` in the same way as the Git layers above. For sibling checkouts, add this entry to the existing `layers` list (replacing `layers: []` if empty):

```yaml
layers:
  - id: gpt-model-policy
    source: ../layercake
    manifest: examples/layers/gpt-model-policy/layer.yaml
    branch: main
```

Run `make update` and `make config`, review and commit the manifest and lock, then run `make up`. In the workspace shell, `cat /opt/layercake/model-policy.md` displays the mounted read-only policy. It supplies guidance for choosing models and reasoning effort. Agents still need to verify which choices and tools are available.

For a different provider or custom selection rules, copy and edit the policy as `.agents/model-policy.md` in your project root. This project policy takes precedence over the shared file and also works for agents running on the host. To share the custom policy across projects, copy the example layer into your own Git repository, edit `model-policy.md`, and reference that repository and manifest instead. Keep the mount target `/opt/layercake/model-policy.md`. Removing the layer entry and the project policy restores the default selection criteria after `make update` and `make up`.

## Install tools in the image

Place project installations between `FROM base` and `USER dev` in the project Dockerfile. For example, add tools to the Debian variant with:

```dockerfile
RUN apt-get update \
    && apt-get install -y --no-install-recommends golang-go jq git-delta zsh \
    && rm -rf /var/lib/apt/lists/*
```

For Alpine, use `RUN apk add --no-cache go jq zsh`. Both variants already include Node and Python 3. To use Zsh, install it in the image and set `shell: /bin/zsh` in `workspace.yaml`.

Examples of optional CLI installations:

| Tool | Dockerfile instruction | OpenSpec tool ID, if configured |
| --- | --- | --- |
| Codex | `RUN npm install -g @openai/codex@latest` | `codex` |
| Claude Code | `RUN npm install -g @anthropic-ai/claude-code@latest` | `claude` |
| OpenCode 2 | `RUN npm install -g @opencode/cli@latest` | `opencode` |
| DeepSeek Harness | `RUN npm install -g @deepseek-ai/dsh@latest` | `dsh` |

`latest` selects the provider's npm release channel at build time. For Codex, install `procps` first for its background process (the Alpine package is `procps-ng`). Rebuild the image with `make rebuild`, apply it with `make up`, then use `make shell` to sign in. The home directory persists per checkout. When moving settings between containers, let each CLI regenerate its own package and daemon directories. If your project provides OpenSpec integration, configure it for the tools you install.

For the DeepSeek web UI, use `dsh web --no-open` in the workspace, forward port 3080 in VS Code and open the URL printed by the tool. Use `dsh headless` for terminal operation.

## Seed a home directory

Copy the [dotfiles example directory](../examples/dotfiles/) to `layers/dotfiles/` in your project and add it to the `layers` list in `workspace.yaml`:

```yaml
layers:
  - id: dotfiles
    contributes:
      context: ./layers/dotfiles
      dockerfile: ./layers/dotfiles/Dockerfile
```

The example puts a Git configuration in the image home. Docker copies it to a new home volume on first use. To update an existing home, apply the change there explicitly. An executable `/usr/local/bin/devenv-home` hook can run startup commands.

## Reuse a tmux or locale layer

Point a layer at a checkout or accessible URL of the template repository. Replace the example path with yours. After editing the profile, run `make update`, review and commit its manifest and lock, then run `make up`.

```yaml
layers:
  - id: tmux-defaults
    source: /path/to/devenv-template
    manifest: examples/layers/tmux/layer.yaml
    branch: main
```

The [tmux layer](../examples/layers/tmux/) enables the mouse and OSC 52 clipboard integration. Allow clipboard writes in the terminal for OSC 52. Use `Ctrl-b`, then `]` to paste the last tmux buffer. A custom `TERM` may need additional terminfo data in the image.

For English messages and US formats on Debian, use the [US locale layer](../examples/layers/locale-en-us/) with `manifest: examples/layers/locale-en-us/layer.yaml` and a distinct layer ID. It generates `en_US.UTF-8` and sets `LANG` and `LC_ALL`. After `make up`, run `locale` and `locale charmap` in a new workspace shell to verify the categories and encoding.
