"""Abrupt-restart storage acceptance on persistent test disks.

The operator's disposable client VM owns explicit persistent test disks
(destination and state) plus an unchanged source fixture - shared folders
or ephemeral storage are rejected. The controller runs OUTSIDE the guest:
it records a persistence-boundary marker, abruptly stops the guest without
guest shutdown, restarts the same disks, and then verifies recovery
independently (source hashes, no-overwrite, receipt/journal reconciliation
and fresh verification before confirmation).

The interrupt is SYNCHRONIZED at the selected persistence operation: the
in-guest harness starts the import with the opt-in barrier of the test
package, so the import itself announces the durable result of publication,
the target receipt or the local commit before the harness confirms the
stopped state (see `infra/vm/powerloss-harness.sh` and `mdma.barriers`).
Each boundary is validated against its own durable artifacts, so a persisted
receipt without a local commit is never reported as a publication interrupt.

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


def read_boundary_marker(marker_dir: str, boundary: str, run_id: str | None = None) -> dict | None:
    """Read a marker written by the in-guest harness after a boundary."""
    path = marker_path(marker_dir, boundary, run_id)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def marker_path(marker_dir: str, boundary: str, run_id: str | None = None) -> str:
    """Marker path for a boundary, scoped to one run when a run id is given.

    A run-scoped path prevents a marker left over from an earlier import
    from being mistaken for the CURRENT run's boundary observation.
    """
    if run_id:
        return os.path.join(marker_dir, run_id, boundary)
    return os.path.join(marker_dir, f"{boundary}.json")


def barrier_directory(marker_dir: str, run_id: str) -> str:
    """Directory of the in-guest persistence-barrier handshake.

    The harness and the import synchronize here (see `mdma.barriers`); the
    controller only removes it before a run so a handshake file from an
    earlier run can never be mistaken for the current one.
    """
    return os.path.join(marker_dir, run_id, "barrier")


def new_run_id() -> str:
    import secrets
    import time

    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(4)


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


def _remote_sha256(ssh, base_dir: str) -> tuple[bool, dict[str, str]]:
    """Hashes of every file under a guest path, with a measurement flag.

    A failed or unusable measurement is reported as such; missing output is
    NEVER silently treated as "no files" (two failed measurements must not
    look like an unchanged source).
    """
    from mdma.ssh_target import posix_quote

    quoted = posix_quote(base_dir).decode()
    result = ssh(
        f"cd {quoted} 2>/dev/null && find . -type f -print0 | sort -z | xargs -0 sha256sum"
    )
    if result.returncode != 0 or not (result.stdout or "").strip():
        return False, {}
    hashes: dict[str, str] = {}
    for line in result.stdout.splitlines():
        digest, _, name = line.partition("  ")
        if not name or len(digest) != 64:
            return False, {}
        hashes[name.removeprefix("./")] = digest
    if not hashes:
        return False, {}
    return True, hashes


#: Confirmation token the harness writes into an ACCEPTED marker. A marker
#: without it (or an `.unconfirmed` note) is rejected: the run was not
#: provably interrupted at the boundary.
HELD = "held"
EXITED = "exited"


def _remote_marker(ssh, path: str) -> list[str]:
    """Read a marker file from the guest; empty list when absent."""
    from mdma.ssh_target import posix_quote

    result = ssh(f"cat -- {posix_quote(path).decode()} 2>/dev/null")
    if result.returncode != 0 or not (result.stdout or "").strip():
        return []
    return (result.stdout or "").splitlines()


def _remote_job_id(ssh, import_log: str, marker_dir: str, run_id: str) -> str | None:
    from mdma.ssh_target import posix_quote

    marker_job = marker_path(marker_dir, "job-id", run_id)
    captured = _remote_marker(ssh, marker_job)
    if captured and captured[0].strip():
        return captured[0].strip()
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
    storage_stack: dict | None = None,
    run_id: str | None = None,
    ssh=None,
    poll_timeout: float = 600.0,
    poll_interval: float = 1.0,
    clock=time.monotonic,
) -> dict:
    """One abrupt-restart run at the requested boundary, with recovery.

    Takes over the ACTUALLY STARTED guest (``handle``), starts the import
    through the shipped in-guest harness, waits for the boundary marker that
    belongs to THIS run (pre-existing markers and barrier handshake files are
    removed first and the path is run-scoped), abruptly stops the guest
    without shutdown, restarts the SAME persistent disks and verifies
    recovery independently. The harness only writes that marker after the
    import itself announced the selected persistence operation and the
    harness validated the durable state of that operation. The result
    carries the CURRENT guest handle back to the caller, so ownership of the
    restarted guest (and its disk locks) never gets lost. Nothing here claims
    an observation it did not make.
    """
    if boundary not in BOUNDARIES:
        raise PowerlossEnvironmentError(
            f"unknown boundary {boundary!r}; expected one of {', '.join(BOUNDARIES)}"
        )
    ssh = ssh or _default_ssh(environment)
    run_id = run_id or new_run_id()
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
        return _procedure_result(boundary, handle, results, "guest not running", run_id)

    results.append(
        scenario(
            f"powerloss.guest-live:{boundary}",
            "passed",
            f"guest pid {handle.pid} is running",
        )
    )

    # 2. Independent pre-state; measurement failures are explicit.
    source_ok_before, source_before = _remote_sha256(ssh, source_dir)
    target_ok_before, target_before = _remote_sha256(ssh, target_dir)
    for name, ok in (
        ("source-before", source_ok_before),
        ("target-before", target_ok_before),
    ):
        results.append(
            scenario(
                f"powerloss.measure:{name}",
                "passed" if ok else "failed",
                "independent hash inventory captured"
                if ok
                else "hash inventory could not be measured; recovery cannot be proven",
            )
        )
    if not source_ok_before or not target_ok_before:
        return _procedure_result(
            boundary, handle, results, "pre-state measurement failed", run_id
        )

    # 3. The marker path belongs to THIS run only; stale markers, notes and
    #    barrier handshake files are removed so an earlier run can never be
    #    mistaken for the current boundary observation.
    marker = marker_path(marker_dir, boundary, run_id)
    ssh(
        f"rm -rf {barrier_directory(marker_dir, run_id)} "
        f"{marker} {marker}.unconfirmed "
        f"{marker_path(marker_dir, 'job-id', run_id)}"
    )

    # 4. Start the import through the shipped harness (writes the marker).
    started = ssh(start_command, timeout=60.0)
    if started.returncode != 0:
        results.append(
            scenario(
                f"powerloss.import-start:{boundary}",
                "failed",
                f"cannot start the import: {(started.stderr or '').strip()[-200:]}",
            )
        )
        return _procedure_result(boundary, handle, results, "import start failed", run_id)

    # 5. Observe the REAL, run-scoped boundary marker and require its
    #    CONFIRMATION token: the harness writes it only after it proved the
    #    import stopped at the boundary. An unconfirmed note is rejected.
    expected_token = EXITED if boundary == "local-commit" else HELD
    unconfirmed = marker_path(marker_dir, f"{boundary}.unconfirmed", run_id)
    deadline = clock() + poll_timeout
    marker_lines: list[str] = []
    while clock() < deadline:
        marker_lines = _remote_marker(ssh, marker)
        if marker_lines:
            break
        if _remote_marker(ssh, unconfirmed):
            marker_lines = []
            break
        time.sleep(poll_interval)
    token = marker_lines[1].strip() if len(marker_lines) > 1 else ""
    confirmed = bool(marker_lines) and token == expected_token
    detail = (
        f"marker {marker} observed with confirmed token '{token}' for run {run_id}"
        if confirmed
        else (
            f"marker {marker} carried token '{token or 'none'}' instead of "
            f"'{expected_token}'; the interrupt at the boundary is unproven"
        )
    )
    results.append(
        scenario(
            f"powerloss.boundary:{boundary}",
            "passed" if confirmed else "failed",
            detail,
        )
    )
    if not confirmed:
        # No fabricated progress: stop the guest, keep ambiguity documented.
        stop = qemu.abrupt_stop(handle.pid, guest=handle.guest)
        if stop["exit_observed"]:
            handle.release_locks()
        return _procedure_result(
            boundary,
            handle,
            results,
            f"boundary not confirmed (token '{token or 'none'}'): the interrupt "
            "at the boundary is unproven",
            run_id,
        )

    # 6. Abrupt stop WITHOUT guest shutdown; exit must be proven.
    stop = qemu.abrupt_stop(handle.pid, guest=handle.guest)
    results.append(
        scenario(
            f"powerloss.abrupt-stop:{boundary}",
            "passed" if stop["exit_observed"] else "failed",
            stop["detail"],
        )
    )
    if not stop["exit_observed"]:
        return _procedure_result(
            boundary, handle, results, "guest exit unproven; locks retained", run_id
        )
    handle.release_locks()

    # 7. Restart the SAME persistent disks and wait for the guest again.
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
        return _procedure_result(
            boundary, restarted or handle, results, "restart unreachable", run_id
        )

    # 8. Independent recovery verification after the restart.
    source_ok_after, source_after = _remote_sha256(ssh, source_dir)
    source_unchanged = source_ok_after and source_after == source_before
    results.append(
        scenario(
            "powerloss.recovery:source-unchanged",
            "passed" if source_unchanged else "failed",
            "source hashes measured and unchanged"
            if source_unchanged
            else "source changed or the post-restart measurement failed",
        )
    )
    target_ok_after, target_after = _remote_sha256(ssh, target_dir)
    missing = [name for name in target_before if name not in target_after]
    changed = [
        name
        for name, digest in target_before.items()
        if name in target_after and target_after[name] != digest
    ]
    no_overwrite = target_ok_after and not missing and not changed
    if not target_ok_after:
        detail = "post-restart target measurement failed"
    elif missing:
        detail = "missing previously existing files: " + ", ".join(sorted(missing))
    elif changed:
        detail = "overwritten previously existing files: " + ", ".join(sorted(changed))
    else:
        detail = f"all {len(target_before)} pre-existing files unchanged"
    results.append(
        scenario(
            "powerloss.recovery:no-overwrite",
            "passed" if no_overwrite else "failed",
            detail,
        )
    )

    job_id = _remote_job_id(ssh, import_log, marker_dir, run_id)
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
    result = _procedure_result(
        boundary, restarted or handle, results, "recovery verified", run_id
    )
    if storage_stack is not None:
        result["storage_stack"] = storage_stack
    return result


def finish(handle: qemu.GuestHandle, *, state_root: str = qemu.STATE_ROOT) -> dict:
    """Safely complete a procedure chain: stop the guest, release its locks.

    The last scenario's handle is stopped with a PROVEN exit so the disk
    locks are released; an unproven exit keeps the locks and reports the
    retained state instead of pretending the guest is gone.
    """
    stop = qemu.stop_guest(handle, state_root=state_root)
    return {
        **stop,
        "locks_released": bool(stop["exit_observed"]),
        "retained": (
            [] if stop["exit_observed"] else [f"guest {handle.guest.name} pid {handle.pid}"]
        ),
    }


def harness_start_command(
    *,
    harness: str,
    run_id: str,
    boundary: str,
    source: str,
    marker_dir: str,
    target: str,
    import_log: str,
    harness_log: str,
    mdma: str = "~/venv/bin/mdma",
) -> str:
    """Build the ASYNCHRONOUS harness command for one boundary.

    The harness must be started in the background: it holds the guest at
    the selected boundary so the controller's abrupt stop interrupts a
    genuinely in-flight import. A synchronous invocation would block the
    controller until the import finished and then "interrupt" a completed
    run.
    """
    if boundary not in BOUNDARIES:
        raise PowerlossEnvironmentError(
            f"unknown boundary {boundary!r}; expected one of {', '.join(BOUNDARIES)}"
        )
    from mdma.ssh_target import posix_quote

    def q(value: str) -> str:
        return posix_quote(value).decode("ascii")

    argv = [
        q(harness),
        q(run_id),
        q(boundary),
        q(source),
        q(marker_dir),
        q(target),
        q(import_log),
        "--",
        q(mdma),
        "import",
        q(source),
        "--profile",
        "powerloss",
        "--json",
    ]
    return "nohup " + " ".join(argv) + f" > {q(harness_log)} 2>&1 & echo $!"


def _procedure_result(
    boundary: str,
    handle: qemu.GuestHandle,
    results: list[dict],
    detail: str,
    run_id: str | None = None,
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
        "run_id": run_id,
        "handle": handle,
        "scenarios": results,
        "status": "passed" if all(s == "passed" for s in statuses) else "incomplete",
        "detail": detail,
        "storage_stack": {
            **getattr(guest, "storage_stack", {}),
            "accelerator": getattr(guest, "accelerator", ""),
            "cache_mode": getattr(guest, "cache_mode", ""),
        },
        "recovery": (
            "verification performed after restart; physical power-loss proof is "
            "out of scope for a VM stop"
        ),
    }
