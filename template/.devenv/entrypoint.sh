#!/bin/sh
set -eu

if [ ! -x "$SHELL" ]; then
    printf 'Konfigurierte Shell ist nicht ausführbar: %s\n' "$SHELL" >&2
    exit 1
fi

# Optional user hook, run before the template fills any missing defaults.
if [ -x /usr/local/bin/devenv-home ]; then
    /usr/local/bin/devenv-home
fi
tmux_config="${XDG_CONFIG_HOME:-$HOME/.config}/tmux/tmux.conf"
if [ ! -e "$HOME/.tmux.conf" ] && [ ! -L "$HOME/.tmux.conf" ] \
    && [ ! -e "$HOME/.config/tmux/tmux.conf" ] && [ ! -L "$HOME/.config/tmux/tmux.conf" ] \
    && [ ! -e "$tmux_config" ] && [ ! -L "$tmux_config" ]; then
    (
        set -C
        printf '%s\n' 'source-file /usr/local/share/devenv/tmux.conf.default' > "$HOME/.tmux.conf"
    )
fi
exec "$@"
