#!/bin/sh
# Root supervises the socket proxy; the requested command runs as the dev user.
set -eu
source_socket=/var/run/docker-host.sock
target_socket=/var/run/docker.sock
if [ ! -S "$source_socket" ]; then
    printf 'Docker-Host-Socket fehlt: %s. DOCKER_SOCKET_PATH auf dem Host prüfen.\n' "$source_socket" >&2
    exit 1
fi
dev_user=$(cat /etc/dev-user)
proxy_pid=
command_pid=
watch_pid=
cleanup() {
    trap - EXIT TERM INT HUP
    [ -z "$watch_pid" ] || kill -TERM "$watch_pid" 2>/dev/null || :
    [ -z "$command_pid" ] || kill -TERM "-$command_pid" 2>/dev/null || :
    [ -z "$proxy_pid" ] || kill -TERM "-$proxy_pid" 2>/dev/null || :
    [ -z "$command_pid" ] || wait "$command_pid" 2>/dev/null || :
    [ -z "$proxy_pid" ] || wait "$proxy_pid" 2>/dev/null || :
    [ -z "$watch_pid" ] || wait "$watch_pid" 2>/dev/null || :
    rm -f "$target_socket"
}
trap cleanup EXIT
trap 'exit 143' TERM HUP
trap 'exit 130' INT
rm -f "$target_socket"
setsid socat "UNIX-LISTEN:$target_socket,fork,mode=0660,user=root,group=docker" "UNIX-CONNECT:$source_socket" &
proxy_pid=$!
attempt=0
while [ ! -S "$target_socket" ]; do
    attempt=$((attempt + 1))
    if ! kill -0 "$proxy_pid" 2>/dev/null || [ "$attempt" -ge 50 ]; then
        printf 'Docker-Socket-Proxy konnte nicht gestartet werden.\n' >&2
        exit 1
    fi
    sleep 0.1
done
export HOME=$(getent passwd "$dev_user" | cut -d: -f6)
export USER="$dev_user" LOGNAME="$dev_user"
setsid setpriv --reuid="$dev_user" --regid="$(id -g "$dev_user")" --init-groups "$@" <&0 &
command_pid=$!
(
    while kill -0 "$command_pid" 2>/dev/null; do
        if ! kill -0 "$proxy_pid" 2>/dev/null; then
            printf 'Docker-Socket-Proxy unerwartet beendet.\n' >&2
            kill -TERM "$$"
            exit
        fi
        sleep 1
    done
) &
watch_pid=$!
status=0
wait "$command_pid" || status=$?
exit "$status"
