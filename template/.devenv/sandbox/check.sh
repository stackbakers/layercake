#!/bin/sh
set -eu

profile=${1:-${DEVENV_SANDBOX_PROFILE:-}}
[ -n "$profile" ] || exit 0

if [ "$(id -un)" != dev ]; then
    printf '%s\n' 'Workspace-Sandbox als Benutzer dev prüfen.' >&2
    exit 1
fi

if [ "$(cat /proc/self/attr/current)" != "$profile (enforce)" ]; then
    printf 'AppArmor-Profil %s ist im Dev-Container nicht im Enforce-Modus.\n' "$profile" >&2
elif bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / --dev /dev --proc /proc -- /bin/true; then
    exit 0
fi

printf '%s\n' 'Workspace-Sandbox fehlt. Auf dem Docker-Host make down und make up ausführen.' \
    'In VS Code anschließend Reopen in Container verwenden. Siehe README.md.' >&2
exit 1
