#!/bin/sh
set -eu

if [ ! -x "$SHELL" ]; then
    printf 'Konfigurierte Shell ist nicht ausführbar: %s\n' "$SHELL" >&2
    exit 1
fi

# VS Code recognizes shells by the name of the executable it starts.
custom_shells=/usr/local/libexec/devenv/shell-custom
case "$SHELL" in
    */../*|*/..) ;;  # Keep the alias inside the private directory.
    /*)
        if [ ! -x "/usr/local/libexec/devenv/shell$SHELL" ] && [ -w "$custom_shells" ]; then
            launcher="$custom_shells$SHELL"
            mkdir -p "${launcher%/*}"
            ln -sfnT /usr/local/libexec/devenv/editor-shell "$launcher"
        fi
        ;;
esac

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
