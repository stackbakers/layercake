#!/bin/sh
# Explicit host administration: no sysctl changes or docker-default replacement.
set -eu
if [ "$(id -u)" -ne 0 ]; then
    printf 'Run on the Docker host after review: sudo sh infra/security/install-host.sh\n' >&2
    exit 1
fi
security_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
target=/etc/apparmor.d/devenv-agent-delivery-v1
command -v apparmor_parser >/dev/null || {
    printf 'Install the host AppArmor parser (ABI 4 required) first.\n' >&2
    exit 1
}
apparmor_parser --skip-kernel-load --skip-cache "$security_dir/apparmor.profile"
if [ -e "$target" ] && ! cmp -s "$security_dir/apparmor.profile" "$target"; then
    printf 'Existing profile differs: %s. Review and update it explicitly; refusing overwrite.\n' "$target" >&2
    exit 1
fi
install -m 0644 "$security_dir/apparmor.profile" "$target"
apparmor_parser -r "$target"
printf 'Installed/loaded devenv-agent-delivery-v1. No global Docker or sysctl changes.\n'
