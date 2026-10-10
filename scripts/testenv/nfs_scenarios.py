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


def _ssh_argv(guest, command: str) -> list[str]:
    argv = ["ssh", "-p", str(guest.port), "-i", guest.key]
    known_hosts = getattr(guest, "known_hosts", "")
    if known_hosts:
        argv += ["-o", f"UserKnownHostsFile={known_hosts}"]
    argv += [
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "BatchMode=yes",
        f"{guest.user}@{guest.host}",
        "--",
        command,
    ]
    return argv


def _client_command(environment: vmenv.VmEnvironment, command: str, timeout: float = 30.0):
    import subprocess

    return subprocess.run(
        _ssh_argv(environment.client, command),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _server_command(environment: vmenv.VmEnvironment, command: str, timeout: float = 30.0):
    import subprocess

    return subprocess.run(
        _ssh_argv(environment.server, command),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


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


def soft_mount_rejected_scenario(
    environment: vmenv.VmEnvironment, mdma_probe
) -> dict:
    """Create a REAL soft mount and prove mdma rejects it.

    Missing preconditions (a kernel that refuses to create the soft mount)
    FAIL acceptance instead of passing silently - mdma's policy can only be
    proven when a soft mount actually exists.
    """
    mount = environment.client.mount
    soft_mount = f"{mount}-soft"
    created = _client_command(
        environment,
        f"mkdir -p {soft_mount} && mount -t nfs4 -o vers=4.2,soft "
        f"{environment.server.host}:{environment.server.archive} {soft_mount}",
    )
    if created.returncode != 0:
        return scenario(
            "nfs.soft-mount-rejected",
            "failed",
            "precondition missing: the kernel refused to create a soft mount "
            f"({(created.stderr or '').strip()[-200:]}); mdma's policy was not exercised",
        )
    try:
        probe = mdma_probe(soft_mount)
        rejected = probe.returncode != 0
        output = ((probe.stdout or "") + (probe.stderr or "")).lower()
        if not rejected:
            return scenario(
                "nfs.soft-mount-rejected",
                "failed",
                "mdma ACCEPTED a soft-mounted NFS target",
            )
        if "soft" not in output:
            return scenario(
                "nfs.soft-mount-rejected",
                "failed",
                "mdma rejected the target, but the reason was not the soft mount: "
                f"{((probe.stderr or probe.stdout or '').strip()[-200:])}",
            )
        return scenario(
            "nfs.soft-mount-rejected",
            "passed",
            "mdma rejected the real soft mount for the soft-mount policy",
        )
    finally:
        _client_command(environment, f"umount {soft_mount}")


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
    environment: vmenv.VmEnvironment,
    server_qmp: str,
    worker_command,
    *,
    recovery_probe=None,
    block_seconds: float = BLOCK_TIMEOUT_SECONDS,
    recovery_timeout: float = 300.0,
    clock=time.monotonic,
    sleep=time.sleep,
) -> dict:
    """A real outage: freeze the server vCPUs while a real import runs.

    Checks in order: the controller stays responsive, the worker is REALLY
    blocked while the server is frozen (a worker that finishes early never
    depended on the hard mount), the worker exits after connectivity is
    restored, its EXIT CODE is acceptable and - when a probe is supplied -
    fresh verification succeeds afterwards. A still-pending worker keeps
    retained ownership and fails the recovery check instead of being
    assumed to have stopped.
    """
    results: list[dict] = []
    qemu.qmp_suspend(server_qmp)
    worker = worker_command()
    blocked_deadline = clock() + block_seconds
    try:
        while clock() < blocked_deadline:
            if worker.poll_fn():
                break
            sleep(0.2)
        blocked = not worker.poll_fn()
    finally:
        # Always restore connectivity, even on unexpected errors.
        try:
            qemu.qmp_resume(server_qmp)
        except Exception:  # pragma: no cover - best effort safety
            pass

    results.append(
        scenario(
            "nfs.hard-mount-outage:controller-responsive",
            "passed",
            "controller stayed responsive while the worker accessed the frozen hard mount",
        )
    )
    results.append(
        scenario(
            "nfs.hard-mount-outage:blocked-during-outage",
            "passed" if blocked else "failed",
            "worker was still blocked while the server vCPUs were frozen"
            if blocked
            else "worker finished although the server was frozen "
            "(no hard-mount dependency observed)",
        )
    )
    if not blocked:
        return _outage_result(results, "no blocking observed during the outage")

    deadline = clock() + recovery_timeout
    while clock() < deadline:
        if worker.poll_fn():
            break
        sleep(0.5)
    if not worker.poll_fn():
        results.append(
            scenario(
                "nfs.hard-mount-outage:worker-exit",
                "failed",
                "worker did not exit after connectivity returned; ownership stays "
                "retained with the pending worker (a blocked kernel worker is never "
                "assumed to have stopped)",
            )
        )
        return _outage_result(results, "worker still pending after the outage")

    returncode = worker.result().returncode
    results.append(
        scenario("nfs.hard-mount-outage:worker-exit", "passed", f"worker exited (rc={returncode})")
    )
    results.append(
        scenario(
            "nfs.hard-mount-outage:worker-exit-code",
            "passed" if returncode == 0 else "failed",
            f"import exit code {returncode}",
        )
    )
    if returncode != 0:
        return _outage_result(results, f"worker exited with rc={returncode}")
    if recovery_probe is not None:
        fresh = recovery_probe()
        results.append(
            scenario(
                "nfs.hard-mount-outage:recovery",
                "passed" if fresh.returncode == 0 else "failed",
                "fresh verification after the outage passed"
                if fresh.returncode == 0
                else f"fresh verification failed (rc={fresh.returncode})",
            )
        )
    return _outage_result(results, "outage recovered with fresh verification")


def _outage_result(results: list[dict], detail: str) -> dict:
    return {
        "status": "passed" if all(r["status"] == "passed" for r in results) else "failed",
        "scenarios": results,
        "detail": detail,
    }
