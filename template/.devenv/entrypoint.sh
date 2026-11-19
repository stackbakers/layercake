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

# Optional user hook from the image.
if [ -x /usr/local/bin/devenv-home ]; then
    /usr/local/bin/devenv-home
fi
if [ -r /usr/local/libexec/devenv/activate-home.py ]; then
    python3 /usr/local/libexec/devenv/activate-home.py
fi
exec "$@"
