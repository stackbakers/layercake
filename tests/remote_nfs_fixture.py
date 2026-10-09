"""Externally provisioned NFS/SSH acceptance environment.

The loopback NFS suite (``tests/nfs_fixture.py``) remains the fast
baseline inside disposable VMs. This fixture connects to a separately
provisioned server/client VM pair declared by a run manifest and verifies
that the client really uses a genuine hard NFS mount before any mdma
scenario runs. Synthetic mount records or local stubs can never satisfy
these checks.
"""

from __future__ import annotations

import os
import subprocess
import sys

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(WORKSPACE, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import vmenv  # noqa: E402


class RemoteNfsUnavailable(RuntimeError):
    """The external NFS/SSH environment is not declared or not usable."""


def _q(value: str) -> str:
    from mdma.ssh_target import posix_quote

    return posix_quote(value).decode("ascii")


class RemoteNfsEnvironment:
    """Handle for one externally provisioned NFS server/client VM pair."""

    def __init__(self, environment: vmenv.VmEnvironment):
        self.environment = environment
        self.client = environment.client
        self.server = environment.server

    @classmethod
    def from_manifest(cls, path: str | None = None) -> RemoteNfsEnvironment:
        try:
            return cls(vmenv.load_environment(path))
        except vmenv.VmEnvironmentError as exc:
            raise RemoteNfsUnavailable(str(exc)) from exc

    # -- guest command execution -------------------------------------------

    def run_on_client(self, command: str, timeout: float = 120.0) -> subprocess.CompletedProcess:
        argv = [
            "ssh",
            "-p",
            str(self.client.port),
            "-i",
            self.client.key,
        ]
        if getattr(self.client, "known_hosts", ""):
            argv += ["-o", f"UserKnownHostsFile={self.client.known_hosts}"]
        argv += [
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "BatchMode=yes",
            f"{self.client.user}@{self.client.host}",
            "--",
            command,
        ]
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)

    def run_mdma(self, *args: str, timeout: float = 300.0) -> subprocess.CompletedProcess:
        """Run mdma inside the client guest as the (non-root) test user."""
        quoted = " ".join(_q(arg) for arg in args)
        command = f"~/venv/bin/mdma {quoted}"
        return self.run_on_client(command, timeout=timeout)

    # -- mount identity ------------------------------------------------------

    def mount_identity(self) -> dict:
        """Return the real mount identity of the client's archive mount."""
        mount = self.client.mount
        result = self.run_on_client(f"findmnt -kn -o SOURCE,FSTYPE,OPTIONS -- {_q(mount)}")
        if result.returncode != 0 or not result.stdout.strip():
            raise RemoteNfsUnavailable(
                f"no mount found at {mount} on the client; provision the hard mount first"
            )
        fields = result.stdout.strip().splitlines()[-1].split()
        if len(fields) < 3:
            raise RemoteNfsUnavailable(f"unexpected findmnt output: {result.stdout!r}")
        return {"source": fields[0], "fstype": fields[1], "options": fields[2].split(",")}

    def verify_genuine_mount(self) -> dict:
        """Fail unless the client uses a genuine hard NFS mount."""
        identity = self.mount_identity()
        if not identity["fstype"].startswith("nfs"):
            raise RemoteNfsUnavailable(
                f"mount at {self.client.mount} is {identity['fstype']}, not NFS"
            )
        if "hard" not in identity["options"]:
            raise RemoteNfsUnavailable(
                f"mount at {self.client.mount} is not a hard mount "
                f"(options: {','.join(identity['options'])})"
            )
        return identity

    # -- scenario support ------------------------------------------------------

    def source_hashes(self, source_dir: str) -> dict[str, str]:
        """Independent hashes of the (never modified) source fixture."""
        result = self.run_on_client(
            f"cd {_q(source_dir)} && find . -type f -print0 | sort -z "
            "| xargs -0 sha256sum"
        )
        if result.returncode != 0:
            raise RemoteNfsUnavailable(f"cannot hash the source fixture: {result.stderr.strip()}")
        hashes: dict[str, str] = {}
        for line in result.stdout.splitlines():
            digest, _, name = line.partition("  ")
            if name:
                hashes[name.removeprefix("./")] = digest
        return hashes
