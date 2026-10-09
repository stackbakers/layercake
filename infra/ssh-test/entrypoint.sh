#!/bin/sh
# Entrypoint for the minimal ssh-test service.
#
# The controller generates all keys per run and mounts the run directory
# read-only at /run/mdma-ssh-test:
#
#   keys/ssh_host_ed25519_key       server host key
#   keys/id_ed25519_testbash        authorized key for the bash account
#   keys/id_ed25519_testzsh         authorized key for the zsh account
#
# Accounts are created with their designated shells; the shared archive
# directory is group-writable so both accounts operate on the same archive
# without extra privileges. No password login is possible.
set -eu

RUN_DIR=/run/mdma-ssh-test
HOST_KEY=$RUN_DIR/keys/ssh_host_ed25519_key

if [ ! -f "$HOST_KEY" ]; then
    echo "entrypoint: missing host key at $HOST_KEY" >&2
    exit 1
fi

install -m 0600 "$HOST_KEY" /etc/ssh/ssh_host_ed25519_key
install -m 0644 "$HOST_KEY.pub" /etc/ssh/ssh_host_ed25519_key.pub

add_account() {
    name=$1
    shell=$2
    key=$RUN_DIR/keys/id_ed25519_$name
    if ! id "$name" >/dev/null 2>&1; then
        useradd -m -d "/home/$name" -s "$shell" "$name"
    fi
    install -d -m 0700 -o "$name" -g "$name" "/home/$name/.ssh"
    install -m 0600 -o "$name" -g "$name" "$key.pub" "/home/$name/.ssh/authorized_keys"
}

add_account testbash /bin/bash
add_account testzsh /bin/zsh

# Shared group archive, isolated from /workspace and any developer home.
if ! getent group mdma-test >/dev/null 2>&1; then
    addgroup mdma-test
fi
usermod -aG mdma-test testbash
usermod -aG mdma-test testzsh
install -d -m 2770 -o root -g mdma-test /archive

exec /usr/sbin/sshd -D -e
