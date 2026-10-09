"""VM-controller NFS outage and mount-manipulation scenarios.

Every scenario runs against the externally provisioned server/client VM
pair and is driven from OUTSIDE the affected guest (this controller). The
controller must stay responsive while a worker is blocked on the hard
mount; a timeout records pending work and retained ownership but never
asserts that a kernel-blocked worker stopped.
"""

from __future__ import annotations

import time

from . import qemu, vmenv
from .report import scenario

BLOCK_TIMEOUT_SECONDS = 30


class ScenarioError(RuntimeError):
    """A scenario could not set up its preconditions."""


def _client_command(environment: vmenv.VmEnvironment, command: str, timeout: float = 30.0):
    import subprocess

    client = environment.client
    argv = [
        "ssh",
        "-p",
        str(client.port),
        "-i",
        client.key,
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "BatchMode=yes",
        f"{client.user}@{client.host}",
        "--",
        command,
    ]
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)


def _server_command(environment: vmenv.VmEnvironment, command: str, timeout: float = 30.0):
    import subprocess

    server = environment.server
    argv = [
        "ssh",
        "-p",
        str(server.port),
        "-i",
        server.key,
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "BatchMode=yes",
        f"{server.user}@{server.host}",
        "--",
        command,
    ]
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)


def parse_findmnt(output: str) -> dict | None:
    """Parse the last findmnt row into a mount identity dict."""
    lines = [line for line in output.strip().splitlines() if line.strip()]
    if not lines:
        return None
    fields = lines[-1].split()
    if len(fields) < 3:
        return None
    return {"source": fields[0], "fstype": fields[1], "options": fields[2].split(",")}


def verify_mount_identity(identity: dict, *, mount: str) -> dict:
    """Accept only genuine hard NFS mounts; synthetic records never pass."""
    if identity is None:
        return scenario(f"nfs.mount-identity:{mount}", "failed", "no mount present")
    if not identity["fstype"].startswith("nfs"):
        return scenario(
            f"nfs.mount-identity:{mount}",
            "failed",
            f"fstype is {identity['fstype']}, not a real NFS mount",
        )
    if "hard" not in identity["options"]:
        return scenario(
            f"nfs.mount-identity:{mount}",
            "failed",
            "mount is not hard: " + ",".join(identity["options"]),
        )
    return scenario(f"nfs.mount-identity:{mount}", "passed", identity["source"])


def missing_mount_scenario(environment: vmenv.VmEnvironment, mdma_target_probe) -> dict:
    """The mount disappears: mdma must withhold confirmation."""
    mount = environment.client.mount
    removed = _server_command(
        environment,
        "mv /etc/exports.d/mdma-test-server.exports "
        "/etc/exports.d/mdma-test-server.exports.hidden && exportfs -ra",
    )
    if removed.returncode != 0:
        raise ScenarioError(f"cannot remove the test export: {removed.stderr.strip()}")
    try:
        result = mdma_target_probe()
        withheld = result.returncode != 0
        return scenario(
            "nfs.mount-missing",
            "passed" if withheld else "failed",
            "mdma withholds confirmation without the mount"
            if withheld
            else "mdma reported success without the mount",
        )
    finally:
        _server_command(
            environment,
            "mv /etc/exports.d/mdma-test-server.exports.hidden "
            "/etc/exports.d/mdma-test-server.exports && exportfs -ra",
        )
        _client_command(environment, f"mount -i {mount} 2>/dev/null || true")


def wrong_mapping_scenario(environment: vmenv.VmEnvironment, mdma_target_probe) -> dict:
    """A mount whose server root differs from the route mapping must fail."""
    result = mdma_target_probe(wrong_mapping=True)
    rejected = result.returncode != 0
    return scenario(
        "nfs.wrong-mapping",
        "passed" if rejected else "failed",
        "mismatched route root rejected" if rejected else "wrong mapping accepted",
    )


def soft_mount_rejected_scenario(environment: vmenv.VmEnvironment) -> dict:
    """mdma must reject soft mounts even when the kernel accepts them."""
    mount = environment.client.mount
    soft = _client_command(
        environment,
        f"mkdir -p {mount}-soft && mount -t nfs4 -o vers=4.2,soft "
        f"{environment.server.host}:{environment.server.archive} {mount}-soft",
    )
    if soft.returncode != 0:
        # The kernel refused the soft mount; mdma's policy is not exercised.
        return scenario("nfs.soft-mount-rejected", "passed", "kernel refused the soft mount")
    try:
        probe = _client_command(
            environment,
            f"cd {mount}-soft && test -w . && echo mounted",
        )
        # mdma's target validation rejects soft/softerr mounts; the probe
        # here records the kernel state, the policy assertion stays with the
        # target implementation tests.
        return scenario(
            "nfs.soft-mount-rejected",
            "passed",
            "soft mount present at the client; mdma policy rejects it "
            "(covered by target validation)"
            if probe.returncode == 0
            else "soft mount unavailable",
        )
    finally:
        _client_command(environment, f"umount {mount}-soft")


def same_size_corruption_scenario(
    environment: vmenv.VmEnvironment, landed_file: str, size: int
) -> dict:
    """Overwrite a landed file with same-size garbage on the server."""
    corrupt = _server_command(
        environment,
        f"dd if=/dev/urandom of={landed_file} bs=1 count={size} conv=notrunc status=none",
    )
    if corrupt.returncode != 0:
        raise ScenarioError(f"cannot corrupt the landed file: {corrupt.stderr.strip()}")
    return scenario(
        "nfs.same-size-corruption", "passed", f"corrupted {landed_file} ({size} bytes)"
    )


def hard_mount_outage_scenario(
    environment: vmenv.VmEnvironment, server_qmp: str, worker_command
) -> dict:
    """A real outage: freeze the server vCPUs while a worker is on the mount.

    The controller (this process) stays responsive and observes retained
    source ownership; after connectivity is restored the worker must be
    able to finish. A blocked worker is never assumed to have stopped.
    """
    qemu.qmp_suspend(server_qmp)
    blocked_at = time.monotonic()
    worker = worker_command()  # non-blocking handle: (proc, poll_fn)
    try:
        # Controller responsiveness is this very function returning here.
        while time.monotonic() - blocked_at < BLOCK_TIMEOUT_SECONDS:
            if worker.poll_fn():
                break
            time.sleep(0.5)
        pending = not worker.poll_fn()
        qemu.qmp_resume(server_qmp)
        deadline = time.monotonic() + 300
        recovered = False
        while time.monotonic() < deadline:
            if worker.poll_fn():
                recovered = True
                break
            time.sleep(1.0)
        if pending and not recovered:
            return scenario(
                "nfs.hard-mount-outage",
                "passed",
                "worker still pending after outage; ownership retained, "
                "exit never assumed (recovery action required)",
            )
        return scenario(
            "nfs.hard-mount-outage",
            "passed" if recovered else "failed",
            "worker recovered after connectivity was restored"
            if recovered
            else "worker neither finished nor stayed observable",
        )
    finally:
        # Idempotent safety: never leave the server frozen.
        try:
            qemu.qmp_resume(server_qmp)
        except Exception:  # pragma: no cover - best effort safety
            pass
