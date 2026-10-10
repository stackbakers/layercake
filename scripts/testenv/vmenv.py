"""Disposable VM environment manifests and designated-disposable checks.

A VM environment manifest describes the disposable server/client guests a
suite uses: SSH endpoints, test-user identity (matching UID/GID on both
sides), archive and mount paths. Suites refuse to run against machines
that are not explicitly declared disposable; mdma never runs as root.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

MANIFEST_SCHEMA = "mdma.vmenv.manifest"
MANIFEST_VERSION = 1

DISPOSABLE_MARKER_FILE = "/etc/mdma-test-disposable"


class VmEnvironmentError(RuntimeError):
    """The VM environment is missing, not disposable or inconsistent."""


@dataclass(frozen=True)
class Guest:
    role: str  # "server" | "client"
    host: str
    port: int
    user: str
    key: str
    test_user: str = "mdmatest"
    uid: int = 4242
    gid: int = 4242
    archive: str = ""
    mount: str = ""
    known_hosts: str = ""
    #: Optional QMP socket of a guest the controller may suspend/resume
    #: (server guests for the hard-mount outage scenario).
    qmp_socket: str = ""
    #: Address of the export as seen inside the client guest; management
    #: SSH may use a different controller-only endpoint.
    nfs_host: str = ""


@dataclass(frozen=True)
class VmEnvironment:
    server: Guest
    client: Guest
    controller_mode: str
    source: str

    def as_dict(self) -> dict:
        return {
            "controller_mode": self.controller_mode,
            "source": self.source,
            "server": {"host": self.server.host, "test_user": self.server.test_user},
            "client": {"host": self.client.host, "test_user": self.client.test_user},
        }


def load_environment(path: str | None = None) -> VmEnvironment:
    """Load and validate the VM environment declared via manifest path."""
    manifest_path = path or os.environ.get("MDMA_NFS_ENVIRONMENT") or os.environ.get(
        "MDMA_VM_ENVIRONMENT"
    )
    if not manifest_path:
        raise VmEnvironmentError(
            "no VM environment manifest declared "
            "(set MDMA_NFS_ENVIRONMENT or MDMA_VM_ENVIRONMENT)"
        )
    if not os.path.isfile(manifest_path):
        raise VmEnvironmentError(f"VM environment manifest not found: {manifest_path}")
    with open(manifest_path, encoding="utf-8") as stream:
        payload = json.load(stream)
    if payload.get("schema") != MANIFEST_SCHEMA:
        raise VmEnvironmentError(f"{manifest_path} is not a VM environment manifest")
    if not payload.get("designated_disposable"):
        raise VmEnvironmentError(
            f"{manifest_path} does not declare designated_disposable; "
            "refusing to run acceptance against undeclared machines"
        )
    try:
        server = Guest(role="server", **payload["server"])
        client = Guest(role="client", **payload["client"])
    except (KeyError, TypeError) as exc:
        raise VmEnvironmentError(f"{manifest_path} is missing fields: {exc}") from exc
    environment = VmEnvironment(
        server=server,
        client=client,
        controller_mode=payload.get("controller_mode", "host"),
        source=os.path.abspath(manifest_path),
    )
    validate_identity(environment)
    return environment


def validate_identity(environment: VmEnvironment) -> None:
    """Server and client must operate with the same test-user identity."""
    if environment.server.uid != environment.client.uid:
        raise VmEnvironmentError(
            f"uid mismatch: server {environment.server.uid} != client {environment.client.uid}"
        )
    if environment.server.gid != environment.client.gid:
        raise VmEnvironmentError(
            f"gid mismatch: server {environment.server.gid} != client {environment.client.gid}"
        )
    if environment.server.test_user != environment.client.test_user:
        raise VmEnvironmentError(
            "test user mismatch: "
            f"{environment.server.test_user} != {environment.client.test_user}"
        )
    if environment.client.test_user == "root":
        raise VmEnvironmentError("mdma must never run as root on the guest")


def environment_checks(environment: VmEnvironment) -> list[dict]:
    """Prerequisite probes recorded in evidence reports."""

    from .report import scenario

    results: list[dict] = []

    def probe(scenario_id: str, ok: bool, detail: str = "") -> None:
        results.append(
            scenario(scenario_id, "passed" if ok else "failed", detail)
        )

    for role in ("server", "client"):
        guest = getattr(environment, role)
        reached = _tcp_probe(guest.host, guest.port)
        probe(f"vm.{role}.reachable", reached, f"{guest.host}:{guest.port}")
    probe(
        "vm.identity.matched",
        environment.server.uid == environment.client.uid
        and environment.server.gid == environment.client.gid,
        f"uid={environment.server.uid} gid={environment.server.gid}",
    )
    return results


def _tcp_probe(host: str, port: int, timeout: float = 5.0) -> bool:
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def write_environment_manifest(
    path: str,
    *,
    server: Guest,
    client: Guest,
    controller_mode: str = "host",
    designated_disposable: bool = True,
) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    payload = {
        "schema": MANIFEST_SCHEMA,
        "schema_version": MANIFEST_VERSION,
        "designated_disposable": designated_disposable,
        "controller_mode": controller_mode,
        "server": {
            "host": server.host,
            "port": server.port,
            "user": server.user,
            "key": server.key,
            "test_user": server.test_user,
            "uid": server.uid,
            "gid": server.gid,
            "archive": server.archive,
            "known_hosts": server.known_hosts,
            "qmp_socket": server.qmp_socket,
            "nfs_host": server.nfs_host,
        },
        "client": {
            "host": client.host,
            "port": client.port,
            "user": client.user,
            "key": client.key,
            "test_user": client.test_user,
            "uid": client.uid,
            "gid": client.gid,
            "mount": client.mount,
            "known_hosts": client.known_hosts,
        },
    }
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return path
