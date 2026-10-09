"""Provisioning and lifecycle for the minimal helper-free SSH test service.

The controller (host operator or developer container with a supplied
daemon) owns exactly the labelled resources it created:

* the ``ssh-test`` compose service of this project (profile ``ssh-test``),
* the project test network and the ``ssh-test-archive`` volume,
* the per-run directory under ``.run/ssh-test/`` holding generated keys
  and the run manifest.

Everything else - other projects, the home volume, workspace bind - is
never touched. Cleanup failure retains resources and says so instead of
claiming success.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import time
from dataclasses import dataclass

MANIFEST_SCHEMA = "mdma.ssh-test.manifest"
MANIFEST_VERSION = 1

SERVICE = "ssh-test"
ACCOUNTS: dict[str, str] = {"testbash": "/bin/bash", "testzsh": "/bin/zsh"}
USERS = tuple(ACCOUNTS)

#: Commands proving the server is helper-free (must all fail remotely).
HELPER_ABSENCE_COMMANDS = (
    "command -v python3",
    "command -v python",
    "command -v rsync",
    "command -v mdma",
)

RUN_ROOT = os.environ.get("MDMA_SSH_TEST_ROOT", os.path.join(".run", "ssh-test"))
STARTUP_TIMEOUT = 90.0


class SshServiceError(RuntimeError):
    """The ssh-test service could not be provisioned or reached."""


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int


def _run(
    argv: list[str], env: dict[str, str] | None = None, check: bool = True
) -> subprocess.CompletedProcess:
    environment = dict(os.environ)
    if env:
        environment.update(env)
    return subprocess.run(argv, capture_output=True, text=True, check=check, env=environment)


def _compose(compose_file: str, project: str, profile: bool = True) -> list[str]:
    argv = [os.environ.get("DOCKER_CMD", "docker"), "compose", "-f", compose_file, "-p", project]
    if profile:
        argv += ["--profile", "ssh-test"]
    return argv


def _generate_key(path: str, comment: str) -> None:
    _run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", path])


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _compose_port(compose_file: str, project: str) -> Endpoint:
    result = _run(
        _compose(compose_file, project, profile=True) + ["port", SERVICE, "22"], check=False
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise SshServiceError(
            f"cannot resolve the published ssh-test port: {result.stderr.strip()[-300:]}"
        )
    host, _, port = result.stdout.strip().rpartition(":")
    return Endpoint(host or "127.0.0.1", int(port))


def _await_banner(endpoint: Endpoint, timeout: float = STARTUP_TIMEOUT) -> None:
    """Wait until the endpoint speaks an SSH banner."""
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((endpoint.host, endpoint.port), timeout=2.0) as conn:
                conn.settimeout(5.0)
                banner = conn.recv(64).decode("ascii", "replace").strip()
                if banner.startswith("SSH-"):
                    return
                last = f"unexpected banner: {banner!r}"
        except OSError as exc:
            last = str(exc)
        time.sleep(0.5)
    raise SshServiceError(
        f"ssh-test service did not come up at {endpoint.host}:{endpoint.port}: {last}"
    )


def _known_hosts_entry(endpoint: Endpoint, host_key_pub: str) -> str:
    return f"[{endpoint.host}]:{endpoint.port} {host_key_pub}\n"


def provision(
    compose_file: str = "docker-compose.yml",
    project: str | None = None,
    controller_mode: str | None = None,
    run_root: str = RUN_ROOT,
    own_container: str | None = None,
) -> dict:
    """Build, start and probe the ssh-test service; return the run manifest.

    ``project`` defaults to ``COMPOSE_PROJECT_NAME``. In ``container``
    controller mode the developer container is joined to the owned test
    network and the service DNS name is used as endpoint.
    """
    project = project or os.environ.get("COMPOSE_PROJECT_NAME") or "mdma"
    controller_mode = controller_mode or os.environ.get("TEST_CONTROLLER", "host")
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(4)
    run_dir = os.path.join(run_root, run_id)
    keys_dir = os.path.join(run_dir, "keys")
    os.makedirs(keys_dir, mode=0o700, exist_ok=True)

    host_key = os.path.join(keys_dir, "ssh_host_ed25519_key")
    user_keys = {user: os.path.join(keys_dir, f"id_ed25519_{user}") for user in USERS}
    _generate_key(host_key, f"{project}-ssh-test-host")
    for user, key in user_keys.items():
        _generate_key(key, f"{project}-{user}")

    compose_env = {
        "MDMA_SSH_TEST_RUN_DIR": os.path.abspath(run_dir),
        "COMPOSE_PROJECT_NAME": project,
    }
    result = _run(
        _compose(compose_file, project) + ["up", "-d", "--build", SERVICE],
        env=compose_env,
        check=False,
    )
    if result.returncode != 0:
        raise SshServiceError(
            f"starting the ssh-test service failed: {result.stderr.strip()[-500:]}"
        )

    if controller_mode == "container":
        endpoint = Endpoint(SERVICE, 22)
        network = f"{project}-mdma-test"
        container = (
            own_container
            or os.environ.get("MDMA_CONTROLLER_CONTAINER")
            or socket.gethostname()
        )
        joined = _run(["docker", "network", "connect", network, container], check=False)
        if joined.returncode != 0 and "already exists in network" not in joined.stderr:
            _teardown_compose(compose_file, project)
            raise SshServiceError(
                f"cannot join the developer container to the test network {network}: "
                f"{joined.stderr.strip()[-300:]}"
            )
    else:
        endpoint = _compose_port(compose_file, project)

    try:
        _await_banner(endpoint)
    except SshServiceError:
        _teardown_compose(compose_file, project)
        raise

    with open(host_key + ".pub", encoding="ascii") as stream:
        host_key_pub = stream.read().strip()
    known_hosts = os.path.join(run_dir, "known_hosts")
    with open(known_hosts, "w", encoding="ascii") as stream:
        stream.write(_known_hosts_entry(endpoint, host_key_pub))
    os.chmod(known_hosts, 0o600)

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "schema_version": MANIFEST_VERSION,
        "run_id": run_id,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "controller_mode": controller_mode,
        "compose_file": os.path.abspath(compose_file),
        "project": project,
        "endpoint": {"host": endpoint.host, "port": endpoint.port},
        "users": {
            user: {"key": os.path.abspath(key), "shell": ACCOUNTS[user]}
            for user, key in user_keys.items()
        },
        "known_hosts": os.path.abspath(known_hosts),
        "run_dir": os.path.abspath(run_dir),
        "resources": {
            "service": SERVICE,
            "project": project,
            "network": f"{project}-mdma-test",
            "volume": f"{project}-ssh-test-archive",
            "labels": {"mdma.test.role": SERVICE},
        },
    }
    manifest_path = os.path.join(run_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2, sort_keys=True)
        stream.write("\n")
    os.chmod(manifest_path, 0o600)
    return {**manifest, "manifest_path": os.path.abspath(manifest_path)}


def load_manifest(path: str) -> dict:
    with open(path, encoding="utf-8") as stream:
        manifest = json.load(stream)
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise SshServiceError(f"{path} is not an ssh-test run manifest")
    return manifest


def endpoint(manifest: dict) -> Endpoint:
    return Endpoint(manifest["endpoint"]["host"], int(manifest["endpoint"]["port"]))


def helper_absence_commands() -> tuple[str, ...]:
    return HELPER_ABSENCE_COMMANDS


def _account_argv(manifest: dict, user: str) -> list[str]:
    info = manifest["users"][user]
    return [
        "ssh",
        "-p",
        str(manifest["endpoint"]["port"]),
        "-i",
        info["key"],
        "-o",
        f"UserKnownHostsFile={manifest['known_hosts']}",
        "-o",
        "GlobalKnownHostsFile=/dev/null",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "BatchMode=yes",
        f"{user}@{manifest['endpoint']['host']}",
    ]


def remote_run(
    manifest: dict, user: str, command: str, timeout: float = 30.0
) -> subprocess.CompletedProcess:
    """Run one command on the test server as ``user`` with strict host keys."""
    argv = _account_argv(manifest, user) + ["--", command]
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)


def probe_server(manifest: dict) -> dict:
    """Probe accounts, shells and helper absence; return scenario results."""
    from .report import redact, scenario

    results: list[dict] = []
    for user in USERS:
        shell = manifest["users"][user]["shell"]
        executed = remote_run(manifest, user, "echo $SHELL")
        ok = executed.returncode == 0 and executed.stdout.strip() == shell
        results.append(
            scenario(
                f"account:{user}",
                "passed" if ok else "failed",
                redact(f"shell={executed.stdout.strip()!r} rc={executed.returncode}"),
            )
        )
    for command in HELPER_ABSENCE_COMMANDS:
        executed = remote_run(manifest, "testbash", command)
        absent = executed.returncode != 0
        results.append(
            scenario(
                f"helper-absent:{command.split()[-1]}",
                "passed" if absent else "failed",
                "absent" if absent else redact(executed.stdout.strip()),
            )
        )
    return results


def _teardown_compose(compose_file: str, project: str) -> subprocess.CompletedProcess:
    return _run(
        _compose(compose_file, project) + ["down", "-v", "--remove-orphans"],
        env={"COMPOSE_PROJECT_NAME": project},
        check=False,
    )


def teardown(manifest_path: str) -> dict:
    """Remove owned run resources; retain and report anything uncertain."""
    from .report import utc_now

    manifest = load_manifest(manifest_path)
    project = manifest["project"]
    compose_file = manifest.get("compose_file", "docker-compose.yml")
    result = _teardown_compose(compose_file, project)
    retained: list[str] = []
    if result.returncode != 0:
        retained.append(
            f"compose project {project} (down failed: {result.stderr.strip()[-200:]})"
        )
    # Only the owned per-run directory is removed; the run root stays.
    run_dir = manifest["run_dir"]
    if not retained:
        import shutil

        shutil.rmtree(run_dir, ignore_errors=True)
        if os.path.exists(run_dir):
            retained.append(f"run directory {run_dir} could not be removed")
    status = "retained" if retained else "complete"
    return {
        "status": status,
        "retained": retained,
        "actions": [f"docker compose down -v {project}"],
        "finished_at": utc_now(),
    }
