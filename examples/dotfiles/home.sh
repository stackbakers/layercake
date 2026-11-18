#!/bin/sh
set -eu
if [ ! -e "$HOME/.gitconfig" ] && [ ! -L "$HOME/.gitconfig" ]; then
    cp -n /opt/example-dotfiles/.gitconfig "$HOME/.gitconfig"
fi
