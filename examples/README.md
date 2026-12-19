# Examples

Try the [Layercake walkthrough](../README.md#try-two-layers-together) to compose a workspace from two small layers, or explore the individual samples below. These files are opt-in examples in the template repository.

| Example | What it adds |
| --- | --- |
| [JSON tools](layers/json-tools/) | Installs `jq` on Debian or Alpine. |
| [Sample data](layers/sample-data/) | Mounts a synthetic stationery catalog at `/opt/sample-data` as read-only. |
| [tmux defaults](layers/tmux/) | Enables mouse support and integrates the terminal clipboard. |
| [US locale](layers/locale-en-us/) | Generates `en_US.UTF-8` on Debian. |
| [GPT model policy](layers/gpt-model-policy/) | Provides an optional model catalog and reasoning effort guidance to `AGENTS.md`. |
| [Dotfiles](dotfiles/) | Seeds Git settings into a new workspace home directory. |

See the [worked examples](../docs/examples.md) for installing tools, copying layers into a project, using layers directly from Git and updating their pinned revisions.
