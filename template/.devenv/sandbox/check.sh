#!/bin/sh
set -eu

profile=${1:-${DEVENV_SANDBOX_PROFILE:-}}
[ -n "$profile" ] || exit 0

if [ "$(id -un)" != dev ]; then
    printf '%s\n' 'Check the workspace sandbox as user dev.' >&2
    exit 1
fi

if [ "$(cat /proc/self/attr/current)" != "$profile (enforce)" ]; then
    printf 'AppArmor profile %s is not in enforce mode inside the dev container.\n' "$profile" >&2
elif bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / --dev /dev --proc /proc -- /bin/true; then
    exit 0
fi

printf '%s\n' 'Workspace sandbox unavailable. Run make down and make up on the Docker host.' \
    'Then use Reopen in Container in VS Code. See README.md.' >&2
exit 1
