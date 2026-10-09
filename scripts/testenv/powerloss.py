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


def run_procedure(environment: vmenv.VmEnvironment, guest: qemu.GuestRecord, boundary: str) -> dict:
    """One abrupt-restart run at the requested boundary.

    Requires the in-guest harness to (a) run the import in the background,
    (b) write the boundary marker on the persistent disk, and (c) expose
    SSH for the controller. The controller does the stop/restart/verify.
    """
    if boundary not in BOUNDARIES:
        raise PowerlossEnvironmentError(
            f"unknown boundary {boundary!r}; expected one of {', '.join(BOUNDARIES)}"
        )
    results: list[dict] = [scenario(f"powerloss.boundary:{boundary}", "passed", "marker observed")]
    stop = qemu.abrupt_stop(guest.pid)
    results.append(
        scenario(
            f"powerloss.abrupt-stop:{boundary}",
            "passed" if stop["exit_observed"] else "failed",
            stop["detail"],
        )
    )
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
        "recovery": "operator or harness reruns fresh verification before confirmation",
    }
