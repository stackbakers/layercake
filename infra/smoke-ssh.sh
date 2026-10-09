#!/bin/sh
# Non-root localhost SSH authentication smoke test.
#
# Verifies that the development image can run the isolated sshd fixture and
# authenticate the invoking (non-root) user with generated keys and strict
# host-key checking. Requires no added container privileges; it needs the
# openssh-server binary and a writable /run/sshd privilege separation
# directory (created at image build time; recreated here when permitted).
set -eu

cd "$(dirname "$0")/.."

PYTHON=${PYTHON:-python3}

if [ "$(id -u)" = "0" ]; then
    echo "smoke-ssh: refusing to run as root; the fixture authenticates a non-root user" >&2
    exit 2
fi

if [ ! -d /run/sshd ] && mkdir -p /run/sshd 2>/dev/null; then
    echo "smoke-ssh: created missing /run/sshd privilege separation directory"
fi

exec "$PYTHON" - <<'PY'
import sys

sys.path.insert(0, "tests")

from tests import ssh_fixture  # noqa: E402

try:
    with ssh_fixture.TemporarySshServer() as server:
        alias = server.write_client_config("smoke")
        import os
        import subprocess

        config = os.path.join(server.home, ".ssh", "config")
        result = subprocess.run(
            [
                "ssh",
                "-F",
                config,
                "-o",
                "BatchMode=yes",
                alias,
                "printf",
                "ok",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
except ssh_fixture.SshServerUnavailable as exc:
    print(f"smoke-ssh: environment unavailable: {exc}", file=sys.stderr)
    sys.exit(3)

if result.returncode != 0 or result.stdout.strip() != "ok":
    print(
        f"smoke-ssh: authentication failed (rc={result.returncode}, "
        f"stderr={result.stderr.strip()[-300:]})",
        file=sys.stderr,
    )
    sys.exit(1)

print("smoke-ssh: non-root localhost SSH authentication OK")
PY
