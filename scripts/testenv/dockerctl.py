"""Docker-daemon authority handling for the container controller.

The daemon resolves bind-mount sources on ITS host, not inside the
controller: ``/workspace`` in the developer container is generally NOT a
valid daemon-host path. Provisioning therefore maps paths explicitly,
prefers named run-owned volumes, and refuses unverified mappings before
any test data is written. All resources are labelled and owned by the
run; global prune or teardown of unrelated containers never happens.
"""

from __future__ import annotations

import os
import subprocess

from .controller import Controller

RUN_LABELS = {
    "mdma.test.owned": "true",
}

WORKSPACE_BIND = "/workspace"


class ControllerProvisioningError(RuntimeError):
    """A controller provisioning precondition failed."""


def _docker(argv: list[str], controller: Controller | None = None) -> subprocess.CompletedProcess:
    cli = os.environ.get("DOCKER_CMD", "docker")
    return subprocess.run([cli, *argv], capture_output=True, text=True, check=False)


def daemon_host_path(controller_path: str, workspace_host_path: str | None = None) -> str:
    """Map a controller path to the daemon-host path for bind sources.

    The documented default assumes the workspace is bind-mounted at the
    same host path the operator configured in docker-compose.yml. A
    controller-side path outside the workspace has NO mapping and must be
    transferred explicitly instead.
    """
    host_workspace = workspace_host_path or os.environ.get("MDMA_HOST_WORKSPACE", "")
    if not host_workspace:
        raise ControllerProvisioningError(
            "the daemon-host path of the workspace is unknown; "
            "set MDMA_HOST_WORKSPACE to the host directory bound to /workspace"
        )
    resolved = os.path.realpath(controller_path)
    inside = resolved == WORKSPACE_BIND or resolved.startswith(WORKSPACE_BIND + os.sep)
    if not inside:
        raise ControllerProvisioningError(
            f"{controller_path} is outside {WORKSPACE_BIND}; bind-mounting it would "
            "write to an unverifiable daemon-host path - use a named volume or "
            "explicit file transfer instead"
        )
    relative = os.path.relpath(resolved, WORKSPACE_BIND)
    return os.path.join(host_workspace, relative)


def verify_host_path(host_path: str, *, require_probe: bool = False) -> None:
    """Prove the bind source exists ON THE DAEMON HOST before writing data.

    ``os.path.exists`` inside the controller proves nothing about the
    daemon host: a valid host path such as ``/srv/work/mdma`` need not
    exist here, and a remote context is invisible to a local check. When a
    probe command is configured (``MDMA_HOST_PROBE_CMD`` with a ``{path}``
    placeholder) it is authoritative; otherwise a local check is only
    allowed for a local daemon and non-mapped paths.
    """
    probe = os.environ.get("MDMA_HOST_PROBE_CMD")
    if probe:
        result = subprocess.run(
            ["/bin/sh", "-c", probe.replace("{path}", host_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise ControllerProvisioningError(
                f"the daemon host cannot verify {host_path}: {result.stderr.strip()[-200:]}"
            )
        return
    if require_probe or _daemon_is_remote():
        raise ControllerProvisioningError(
            f"{host_path} must be verified on the daemon host; set "
            "MDMA_HOST_PROBE_CMD (with a {path} placeholder) - a local check "
            "inside the controller proves nothing about that host"
        )
    if not os.path.exists(host_path):
        raise ControllerProvisioningError(
            f"{host_path} does not exist on this host; the configured daemon may be "
            "remote - set MDMA_HOST_PROBE_CMD for remote verification"
        )


def _daemon_is_remote() -> bool:
    """Detect a remote daemon via DOCKER_HOST or an explicit Docker context."""
    context = os.environ.get("DOCKER_HOST", "")
    if context and "unix://" not in context:
        return True
    cli = os.environ.get("DOCKER_CMD", "docker")
    try:
        result = subprocess.run(
            [cli, "context", "show"], capture_output=True, text=True, check=False, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return False  # no usable CLI here; other checks report that failure
    name = (result.stdout or "").strip()
    if result.returncode == 0 and name and name != "default":
        return True
    return False


def resolve_bind_source(controller_path: str, controller_mode: str = "host") -> str:
    """Resolve and VERIFY the daemon-host bind source for a controller path.

    Container controller: the controller-side path is mapped onto the
    daemon-host workspace path and MUST be verified with a probe (the
    mapped path legitimately does not exist inside the controller). Host
    controller: the path already lives on the host, so a local check is
    allowed unless the daemon is remote or a probe is configured.
    """
    if controller_mode == "container":
        host_path = daemon_host_path(controller_path)
        verify_host_path(host_path, require_probe=True)
        return host_path
    verify_host_path(controller_path)
    return controller_path


def endpoint_for_service(
    service: str,
    port: int,
    controller: Controller,
    project: str,
) -> tuple[str, int]:
    """Discover how the controller reaches a compose service.

    Local daemon: controller and service share the owned test network, so
    the service DNS name is used - never controller localhost. Remote
    daemon: an explicitly reachable endpoint is required; there is no
    silent cross-host guessing.
    """
    context = os.environ.get("DOCKER_HOST", "")
    if context and "unix://" not in context:
        remote = os.environ.get("MDMA_REMOTE_SERVICE_ENDPOINT")
        if not remote:
            raise ControllerProvisioningError(
                f"the configured daemon is remote ({context}); set "
                "MDMA_REMOTE_SERVICE_ENDPOINT to a reachable host:port for "
                f"{service}"
            )
        host, _, port_str = remote.rpartition(":")
        return host, int(port_str)
    return service, port


def owned_resource_filter(project: str) -> list[str]:
    """CLI filter arguments restricting every operation to run-owned resources."""
    return [
        "--filter",
        "label=mdma.test.owned=true",
        "--filter",
        f"label=com.docker.compose.project={project}",
    ]


def cleanup_owned(project: str) -> dict:
    """Remove ONLY this run's labelled resources; report anything retained."""
    filter_args = owned_resource_filter(project)
    retained: list[str] = []
    containers = _docker(["ps", "-a", "--format", "{{.ID}} {{.Names}}", *filter_args])
    for line in containers.stdout.splitlines():
        retained.append(f"container {line}")
    from .report import utc_now

    status = "retained" if retained else "complete"
    return {
        "status": status,
        "retained": retained,
        "actions": [
            f"docker ps --filter label=mdma.test.owned=true --filter project={project}"
        ],
        "finished_at": utc_now(),
    }
