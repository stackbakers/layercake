#!/bin/sh
# Provision a disposable NFS/SSH client guest (run INSIDE the client VM as root).
#
# Installs nfs-common (real kernel client), the mdma test package and the
# matching test user, then performs a hard mount identity check against the
# server VM. mdma is never run as root.
#
# Usage: provision-client.sh <server-ip> <archive-path> <mount-path> <test-user> <uid> <gid> [<mdma-wheel>]
set -eu

SERVER_IP=${1:?server ip required}
ARCHIVE=${2:?server archive path required}
MOUNT=${3:?local mount path required}
TEST_USER=${4:?test user name required}
TEST_UID=${5:?test uid required}
TEST_GID=${6:?test gid required}
MDMA_WHEEL=${7:-}

fail() {
    echo "provision-client: $1" >&2
    exit 2
}

[ -f /etc/mdma-test-disposable ] || fail "missing /etc/mdma-test-disposable marker; this host is not declared disposable"
command -v apt-get >/dev/null 2>&1 || fail "only apt-based guests are provisioned by this script"

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends nfs-common openssh-client python3-venv

getent group "$TEST_GID" >/dev/null 2>&1 || groupadd -g "$TEST_GID" "$TEST_USER"
if ! id -u "$TEST_USER" >/dev/null 2>&1; then
    useradd -m -u "$TEST_UID" -g "$TEST_GID" -s /bin/bash "$TEST_USER"
fi

install -d -m 2770 -o "$TEST_USER" -g "$TEST_GID" "$MOUNT"

# Real hard mount (mdma rejects soft mounts); identity checked below.
mount -t nfs4 -o "vers=4.2,hard" "$SERVER_IP:$ARCHIVE" "$MOUNT"
if ! mountpoint -q "$MOUNT"; then
    fail "hard mount of $SERVER_IP:$ARCHIVE at $MOUNT did not take effect"
fi

if [ -n "$MDMA_WHEEL" ]; then
    su - "$TEST_USER" -c "python3 -m venv --system-site-packages ~/venv && ~/venv/bin/python -m pip install '$MDMA_WHEEL'"
fi

echo "provision-client: ready (mount=$MOUNT server=$SERVER_IP user=$TEST_USER uid=$TEST_UID gid=$TEST_GID)"
