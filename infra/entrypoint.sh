#!/bin/sh
set -eu
exec sudo -n -E /usr/local/libexec/docker-session "$@"
