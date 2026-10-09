"""Abrupt-restart storage acceptance on persistent test disks.

The operator's disposable client VM owns explicit persistent test disks
(destination and state) plus an unchanged source fixture - shared folders
or ephemeral storage are rejected. The controller runs OUTSIDE the guest:
it records a persistence-boundary marker, abruptly stops the guest without
guest shutdown, restarts the same disks, and then verifies recovery
independently (source hashes, no-overwrite, receipt/journal reconciliation
and fresh verification before confirmation).

A VM stop is NOT evidence that physical device caches lost power; the
report records the storage stack (filesystem, disk format, hypervisor and
cache settings) and the interruption boundary instead.
"""

from __future__ import annotations

import json
import os
import time

from . import qemu, vmenv
from .report import scenario

#: Interruption boundaries exercised by the acceptance procedure.
BOUNDARIES = ("publication", "target-receipt", "local-commit")

MANIFEST_SCHEMA = "mdma.powerloss.manifest"
MANIFEST_VERSION = 1


class PowerlossEnvironmentError(RuntimeError):
    """The power-loss environment is not usable as declared."""


def layout(state_root: str, name: str = "powerloss") -> dict:
    """Persistent disk/source/state layout for one procedure run."""
    base = os.path.join(state_root, name)
    return {
        "base": base,
        "destination_disk": os.path.join(base, "destination.qcow2"),
        "state_disk": os.path.join(base, "state.qcow2"),
        "source_dir": os.path.join(base, "source"),
        "marker_dir": os.path.join(base, "markers"),
        "results_dir": os.path.join(base, "results"),
        "manifest": os.path.join(base, "layout.json"),
    }


def validate_layout(paths: dict) -> None:
    """Refuse shared-folder or ephemeral layouts for this procedure."""
    state_root = os.path.commonpath([paths["destination_disk"], paths["state_disk"]])
    resolved = os.path.realpath(state_root)
    for prefix in ("/tmp", "/var/tmp", "/dev/shm"):
        if resolved == prefix or resolved.startswith(prefix + os.sep):
            raise PowerlossEnvironmentError(
                f"ephemeral storage {resolved} is not valid for abrupt-restart acceptance"
            )
    for key in ("destination_disk", "state_disk", "source_dir"):
        if not os.path.exists(paths[key]):
            raise PowerlossEnvironmentError(
                f"missing persistent layout element {key}: {paths[key]}"
            )


def write_layout_manifest(paths: dict, guest: qemu.GuestRecord, storage_stack: dict) -> str:
    os.makedirs(os.path.dirname(paths["manifest"]), exist_ok=True)
    payload = {
        "schema": MANIFEST_SCHEMA,
        "schema_version": MANIFEST_VERSION,
        "layout": paths,
        "guest": guest.name,
        "disks": guest.disks,
        "accelerator": guest.accelerator,
        "cache_mode": guest.cache_mode,
        "storage_stack": storage_stack,
        "note": "a VM stop is not physical-device power-loss proof",
    }
    with open(paths["manifest"], "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return paths["manifest"]


def read_boundary_marker(marker_dir: str, boundary: str) -> dict | None:
    """Read a marker written by the in-guest harness after a boundary."""
    path = os.path.join(marker_dir, f"{boundary}.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def marker_path(marker_dir: str, boundary: str) -> str:
    return os.path.join(marker_dir, f"{boundary}.json")


def wait_for_boundary(
    marker_dir: str,
    boundary: str,
    timeout: float = 600.0,
    poll: float = 1.0,
    clock=time.monotonic,
) -> bool:
    """Poll for the boundary marker written on the persistent test disk."""
    deadline = clock() + timeout
    while clock() < deadline:
        if os.path.isfile(marker_path(marker_dir, boundary)):
            return True
        time.sleep(poll)
    return False


def snapshot_existing_files(base_dir: str) -> dict[str, str]:
    """Hash existing destination files to prove none are overwritten."""
    hashes: dict[str, str] = {}
    if not os.path.isdir(base_dir):
        return hashes
    import hashlib

    for directory, _subdirs, names in os.walk(base_dir):
        for name in names:
            path = os.path.join(directory, name)
            digest = hashlib.sha256()
            with open(path, "rb") as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(chunk)
            hashes[os.path.relpath(path, base_dir)] = digest.hexdigest()
    return hashes


def _default_ssh(environment: vmenv.VmEnvironment):
    """Build the client-guest SSH runner used by the procedure."""
    import subprocess

    client = environment.client

    def run(command: str, timeout: float = 120.0) -> subprocess.CompletedProcess:
        argv = [
            "ssh",
            "-p",
            str(client.port),
            "-i",
            client.key,
        ]
        if getattr(client, "known_hosts", ""):
            argv += ["-o", f"UserKnownHostsFile={client.known_hosts}"]
        argv += [
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "BatchMode=yes",
            f"{client.user}@{client.host}",
            "--",
            command,
        ]
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)

    return run


def _remote_sha256(ssh, base_dir: str) -> dict[str, str]:
    """Hashes of every file under a guest path (independent verification)."""
    from mdma.ssh_target import posix_quote

    quoted = posix_quote(base_dir).decode()
    result = ssh(
        f"cd {quoted} 2>/dev/null && find . -type f -print0 | sort -z | xargs -0 sha256sum"
    )
    hashes: dict[str, str] = {}
    for line in (result.stdout or "").splitlines():
        digest, _, name = line.partition("  ")
        if name:
            hashes[name.removeprefix("./")] = digest
    return hashes


def _remote_job_id(ssh, import_log: str) -> str | None:
    from mdma.ssh_target import posix_quote

    quoted = posix_quote(import_log).decode()
    result = ssh(f"grep -o '\"job_id\": *\"[^\"]*\"' {quoted} 2>/dev/null | tail -n 1")
    line = (result.stdout or "").strip()
    if not line:
        return None
    return line.rsplit('"', 2)[1]


def run_procedure(
    environment: vmenv.VmEnvironment,
    handle: qemu.GuestHandle,
    boundary: str,
    *,
    start_command: str,
    import_log: str,
    source_dir: str,
    target_dir: str,
    marker_dir: str,
    relaunch,
    ssh=None,
    poll_timeout: float = 600.0,
    poll_interval: float = 1.0,
    clock=time.monotonic,
) -> dict:
    """One abrupt-restart run at the requested boundary, with recovery.

    Takes over the ACTUALLY STARTED guest (``handle``), starts the import
    inside the guest, waits for the real boundary marker written by the
    in-guest harness, abruptly stops the guest without shutdown, restarts
    the SAME persistent disks and verifies recovery independently. Nothing
    here claims an observation it did not make: an unobserved marker or an
    unproven exit ends the procedure with retained ownership.
    """
    if boundary not in BOUNDARIES:
        raise PowerlossEnvironmentError(
            f"unknown boundary {boundary!r}; expected one of {', '.join(BOUNDARIES)}"
        )
    ssh = ssh or _default_ssh(environment)
    results: list[dict] = []

    # 1. The guest must actually be running.
    if not handle.pid or not qemu._pid_alive(handle.pid):
        results.append(
            scenario(
                f"powerloss.guest-live:{boundary}",
                "failed",
                f"guest pid {handle.pid!r} is not running; start the guest first",
            )
        )
        return _procedure_result(boundary, handle, results, "guest not running")

    results.append(
        scenario(
            f"powerloss.guest-live:{boundary}",
            "passed",
            f"guest pid {handle.pid} is running",
        )
    )

    # 2. Independent pre-state: source hashes and the existing target files.
    source_before = _remote_sha256(ssh, source_dir)
    target_before = _remote_sha256(ssh, target_dir)

    # 3. Start the import in the background inside the guest.
    started = ssh(start_command, timeout=60.0)
    if started.returncode != 0:
        results.append(
            scenario(
                f"powerloss.import-start:{boundary}",
                "failed",
                f"cannot start the import: {(started.stderr or '').strip()[-200:]}",
            )
        )
        return _procedure_result(boundary, handle, results, "import start failed")

    # 4. Observe the REAL boundary marker; never assert it blindly.
    marker = marker_path(marker_dir, boundary)
    deadline = clock() + poll_timeout
    observed = False
    while clock() < deadline:
        if ssh(f"test -f {marker}").returncode == 0:
            observed = True
            break
        time.sleep(poll_interval)
    results.append(
        scenario(
            f"powerloss.boundary:{boundary}",
            "passed" if observed else "failed",
            f"marker {marker} observed on the persistent disk"
            if observed
            else f"marker {marker} was never observed",
        )
    )
    if not observed:
        # No fabricated progress: stop the guest, keep ambiguity documented.
        stop = qemu.abrupt_stop(handle.pid)
        if stop["exit_observed"]:
            handle.release_locks()
        return _procedure_result(boundary, handle, results, "boundary not observed")

    # 5. Abrupt stop WITHOUT guest shutdown; exit must be proven.
    stop = qemu.abrupt_stop(handle.pid)
    results.append(
        scenario(
            f"powerloss.abrupt-stop:{boundary}",
            "passed" if stop["exit_observed"] else "failed",
            stop["detail"],
        )
    )
    if not stop["exit_observed"]:
        return _procedure_result(
            boundary, handle, results, "guest exit unproven; locks retained"
        )
    handle.release_locks()

    # 6. Restart the SAME persistent disks and wait for the guest again.
    restarted = relaunch()
    reachable = False
    deadline = clock() + poll_timeout
    while clock() < deadline:
        if ssh("true").returncode == 0:
            reachable = True
            break
        time.sleep(poll_interval)
    results.append(
        scenario(
            f"powerloss.restart:{boundary}",
            "passed" if reachable else "failed",
            "same disks restarted and guest reachable"
            if reachable
            else "restarted guest did not become reachable",
        )
    )
    if not reachable:
        return _procedure_result(boundary, restarted, results, "restart unreachable")

    # 7. Independent recovery verification after the restart.
    source_after = _remote_sha256(ssh, source_dir)
    results.append(
        scenario(
            "powerloss.recovery:source-unchanged",
            "passed" if source_after == source_before else "failed",
            "source hashes unchanged" if source_after == source_before else "source changed",
        )
    )
    target_after = _remote_sha256(ssh, target_dir)
    overwritten = [
        name
        for name, digest in target_before.items()
        if name in target_after and target_after[name] != digest
    ]
    results.append(
        scenario(
            "powerloss.recovery:no-overwrite",
            "passed" if not overwritten else "failed",
            "no existing file was overwritten"
            if not overwritten
            else "overwritten files: " + ", ".join(sorted(overwritten)),
        )
    )

    job_id = _remote_job_id(ssh, import_log)
    if not job_id:
        results.append(
            scenario(
                "powerloss.recovery:fresh-verification",
                "failed",
                "no job id found in the import log; verification impossible",
            )
        )
    else:
        verify = ssh(f"~/venv/bin/mdma verify {job_id} --json")
        results.append(
            scenario(
                "powerloss.recovery:fresh-verification",
                "passed" if verify.returncode == 0 else "failed",
                f"fresh verification of {job_id} "
                + ("passed" if verify.returncode == 0 else "failed"),
            )
        )
        resume = ssh(f"~/venv/bin/mdma resume {job_id} --json")
        results.append(
            scenario(
                "powerloss.recovery:receipt-reconciliation",
                "passed" if resume.returncode == 0 else "failed",
                f"receipt/journal reconciliation for {job_id} "
                + ("completed" if resume.returncode == 0 else "reported pending work"),
            )
        )
    return _procedure_result(boundary, restarted or handle, results, "recovery verified")


def _procedure_result(
    boundary: str, handle: qemu.GuestHandle, results: list[dict], detail: str
) -> dict:
    guest = getattr(handle, "guest", None)
    statuses = [item["status"] for item in results]
    results.append(
        scenario(
            "powerloss.report-scope",
            "passed",
            "VM interruption recorded; this is not physical-device power-loss evidence",
        )
    )
    return {
        "boundary": boundary,
        "scenarios": results,
        "status": "passed" if all(s == "passed" for s in statuses) else "incomplete",
        "detail": detail,
        "storage_stack": {
            "accelerator": getattr(guest, "accelerator", ""),
            "cache_mode": getattr(guest, "cache_mode", ""),
        },
        "recovery": (
            "verification performed after restart; physical power-loss proof is "
            "out of scope for a VM stop"
        ),
    }
