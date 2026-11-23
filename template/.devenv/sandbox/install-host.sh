#!/bin/sh
# Explicit host administration: no sysctl changes or docker-default replacement.
set -eu
if [ "$(id -u)" -ne 0 ]; then
    printf 'Nach Prüfung auf dem Docker-Host ausführen: sudo sh .devenv/sandbox/install-host.sh\n' >&2
    exit 1
fi
security_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
target=/etc/apparmor.d/devenv-agent-delivery-v1
command -v apparmor_parser >/dev/null || {
    printf 'AppArmor-Parser mit ABI 4 auf dem Docker-Host installieren.\n' >&2
    exit 1
}
apparmor_parser --skip-kernel-load --skip-cache "$security_dir/apparmor.profile"
if [ -e "$target" ] && ! cmp -s "$security_dir/apparmor.profile" "$target"; then
    printf 'Vorhandenes Profil weicht ab. Bitte manuell prüfen: %s\n' "$target" >&2
    exit 1
fi
install -m 0644 "$security_dir/apparmor.profile" "$target"
apparmor_parser -r "$target"
printf 'AppArmor-Profil devenv-agent-delivery-v1 installiert und geladen.\n'
