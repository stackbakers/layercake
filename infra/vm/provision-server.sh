#!/bin/sh
# Provision a disposable NFS server guest (run INSIDE the server VM as root).
#
# Designated-disposable-environment checks run first: the script refuses to
# touch a system that does not look like a dedicated test VM. It installs
# nfs-kernel-server and OpenSSH, creates the test archive with a dedicated
# test user (UID/GID must match the client's test user) and writes an owned
# export entry under /etc/exports.d/.
#
# Usage: provision-server.sh <archive-path> <client-network> <test-user> <uid> <gid>
# Example: provision-server.sh /srv/mdma-test-archive 192.168.121.0/24 mdmatest 4242 4242
set -eu

ARCHIVE=${1:?archive path required}
CLIENT_NETWORK=${2:?client network (CIDR) required}
TEST_USER=${3:?test user name required}
TEST_UID=${4:?test uid required}
TEST_GID=${5:?test gid required}

fail() {
    echo "provision-server: $1" >&2
    exit 2
}

# --- designated-disposable-environment checks ------------------------------
# Refuse when this looks like a production host rather than a disposable
# test VM (marker written by the VM provisioning runbook or cloud-init).
[ -f /etc/mdma-test-disposable ] || fail "missing /etc/mdma-test-disposable marker; this host is not declared disposable"
command -v apt-get >/dev/null 2>&1 || fail "only apt-based guests are provisioned by this script"

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends nfs-kernel-server openssh-server

# --- matching test-user identity -------------------------------------------
getent group "$TEST_GID" >/dev/null 2>&1 || groupadd -g "$TEST_GID" "$TEST_USER"
if ! id -u "$TEST_USER" >/dev/null 2>&1; then
    useradd -m -u "$TEST_UID" -g "$TEST_GID" -s /bin/bash "$TEST_USER"
fi

# --- archive on persistent local storage ------------------------------------
install -d -m 2770 -o "$TEST_USER" -g "$TEST_GID" "$ARCHIVE"

# --- owned export entry (never edit /etc/exports) ---------------------------
ENTRY=/etc/exports.d/mdma-test-server.exports
install -d -m 0755 /etc/exports.d
echo "# mdma disposable test export; removed with the VM" > "$ENTRY"
echo "$ARCHIVE $CLIENT_NETWORK(rw,sync,no_subtree_check,no_root_squash)" >> "$ENTRY"

mkdir -p /run/sshd
exportfs -ra
systemctl enable --now nfs-server >/dev/null 2>&1 || service nfs-kernel-server start

echo "provision-server: ready (archive=$ARCHIVE export-entry=$ENTRY user=$TEST_USER uid=$TEST_UID gid=$TEST_GID)"
