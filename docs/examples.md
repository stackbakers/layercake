# Worked examples

Start with a [generated workspace](../README.md#usage-quickstart). Run Make targets in that checkout. The sample files linked below live in the template repository.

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
