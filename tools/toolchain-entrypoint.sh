#!/bin/sh
set -eu
mkdir -p "$HOME"
# Arbitrary host UIDs need a passwd entry for Git and existing session tests.
# Keep it in the temporary container; never alter the host or /etc/passwd.
if ! id -un >/dev/null 2>&1; then
    toolchain_uid=$(id -u)
    toolchain_gid=$(id -g)
    cat /etc/passwd > "$HOME/passwd"
    printf 'toolchain:x:%s:%s:Toolchain:%s:/bin/sh\n' "$toolchain_uid" "$toolchain_gid" "$HOME" >> "$HOME/passwd"
    cat /etc/group > "$HOME/group"
    printf 'toolchain:x:%s:\n' "$toolchain_gid" >> "$HOME/group"
    for library in /usr/lib/*/libnss_wrapper.so; do
        [ -f "$library" ] || continue
        export LD_PRELOAD="$library"
    done
    export NSS_WRAPPER_PASSWD="$HOME/passwd" NSS_WRAPPER_GROUP="$HOME/group"
fi
exec "$@"
