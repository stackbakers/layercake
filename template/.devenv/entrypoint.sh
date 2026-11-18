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
if [ ! -e "$HOME/.tmux.conf" ] && [ ! -L "$HOME/.tmux.conf" ]; then
    cp -n /usr/local/share/devenv/tmux.conf "$HOME/.tmux.conf"
fi
exec "$@"
