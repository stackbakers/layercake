#!/bin/sh
# Explicit host administration: no sysctl changes or docker-default replacement.
set -eu
if [ "$(id -u)" -ne 0 ]; then
    printf 'After reviewing the profile, run on the Docker host: sudo sh .devenv/sandbox/install-host.sh\n' >&2
    exit 1
fi
security_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
target=/etc/apparmor.d/devenv-agent-delivery-v1
command -v apparmor_parser >/dev/null || {
    printf 'Install the AppArmor parser with ABI 4 on the Docker host.\n' >&2
    exit 1
}
apparmor_parser --skip-kernel-load --skip-cache "$security_dir/apparmor.profile"
if [ -e "$target" ] && ! cmp -s "$security_dir/apparmor.profile" "$target"; then
    printf 'Existing profile differs. Review it manually: %s\n' "$target" >&2
    exit 1
fi
install -m 0644 "$security_dir/apparmor.profile" "$target"
apparmor_parser -r "$target"
printf 'Installed and loaded AppArmor profile devenv-agent-delivery-v1.\n'
