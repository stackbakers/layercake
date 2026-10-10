"""Provisioning and lifecycle for the minimal helper-free SSH test service.

The controller (host operator or developer container with a supplied
daemon) owns exactly the labelled resources it created, in a RUN-SCOPED
compose project (``<dev-project>-ssh-test-<run>``) that never contains the
developer container or the home volume:

* the ``ssh-test`` service of the dedicated
  ``docker-compose.ssh-test.yml``,
* the explicitly named test network and the ``ssh-test-archive`` volume,
* the per-run directory under ``.run/ssh-test/`` holding generated keys
  and the run manifest.

Teardown addresses only these exact names - it never runs a blanket
``compose down -v`` and never touches unrelated projects. Everything
else is never touched. Cleanup failure retains resources and says so
instead of claiming success.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass

from . import dockerctl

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
#: Compose file owning the test service; loaded ONLY by this module.
COMPOSE_FILE = os.environ.get("MDMA_SSH_TEST_COMPOSE", "docker-compose.ssh-test.yml")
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
    try:
        return subprocess.run(argv, capture_output=True, text=True, check=check, env=environment)
    except FileNotFoundError as exc:
        # A missing CLI is a failed step, not a crash: teardown must be
        # able to report retained resources instead of dying midway.
        return subprocess.CompletedProcess(argv, 127, stdout="", stderr=str(exc))


def _compose(
    compose_file: str,
    project: str,
    run_env: dict[str, str] | None = None,
) -> list[str]:
    return [os.environ.get("DOCKER_CMD", "docker"), "compose", "-f", compose_file, "-p", project]


def _run_env(project: str, bind_source: str, service_host: str = "") -> dict[str, str]:
    """The run configuration EVERY compose invocation needs.

    The dedicated compose file interpolates MDMA_SSH_TEST_RUN_DIR on every
    call (up, port, rm) - omitting it breaks everything after the start.
    """
    values = {
        "MDMA_SSH_TEST_RUN_DIR": bind_source,
        "COMPOSE_PROJECT_NAME": project,
    }
    if service_host:
        values["MDMA_SSH_TEST_HOST"] = service_host
    return values


def test_project(dev_project: str, run_suffix: str) -> str:
    """Run-scoped, isolated compose project name for test resources.

    Every provision run gets its OWN project (<dev>-ssh-test-<run>), so
    parallel runs never replace each other's service or keys, and the
    cleanup of an older manifest can never remove a newer run.
    """
    if not run_suffix:
        raise ValueError("a run suffix is required to scope test resources")
    return f"{dev_project}-ssh-test-{run_suffix}"


def _generate_key(path: str, comment: str) -> None:
    _run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", path])


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _compose_port(
    compose_file: str, project: str, run_env: dict[str, str] | None = None
) -> Endpoint:
    result = _run(
        _compose(compose_file, project, run_env=run_env) + ["port", SERVICE, "22"],
        env=run_env,
        check=False,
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
    host = endpoint.host if endpoint.port == 22 else f"[{endpoint.host}]:{endpoint.port}"
    return f"{host} {host_key_pub}\n"


def _verify_generated_host_key(endpoint: Endpoint, expected: str) -> None:
    """Require the reachable endpoint to present this run's generated key."""
    result = _run(
        ["ssh-keyscan", "-T", "5", "-p", str(endpoint.port), "-t", "ed25519", endpoint.host],
        check=False,
    )
    if result.returncode != 0:
        raise SshServiceError(
            f"cannot read the generated ssh-test host key: {result.stderr.strip()[-300:]}"
        )
    expected_fields = expected.split()
    matches = [
        line.split()[1:3]
        for line in result.stdout.splitlines()
        if line.strip() and not line.startswith("#") and len(line.split()) >= 3
    ]
    if len(expected_fields) < 2 or not any(
        fields[0] == expected_fields[0] and fields[1] == expected_fields[1]
        for fields in matches
    ):
        raise SshServiceError("ssh-test endpoint host key does not match this run's generated key")


def _write_recovery_manifest(
    run_dir: str,
    *,
    run_id: str,
    project: str,
    compose_file: str,
    bind_source: str,
    controller_container: str | None,
    service_host: str,
    controller_mode: str,
    retained: list[str],
) -> str:
    path = os.path.join(run_dir, "recovery-manifest.json")
    recovery = {
        "schema": MANIFEST_SCHEMA,
        "schema_version": MANIFEST_VERSION,
        "run_id": run_id,
        "project": project,
        "compose_file": os.path.abspath(compose_file),
        "run_dir": os.path.abspath(run_dir),
        "bind_source": bind_source,
        "controller_mode": controller_mode,
        "endpoint": {"host": service_host, "port": 22},
        "service_host": service_host,
        "users": {},
        "known_hosts": "",
        "host_key_public": "",
        "resources": {
            "service": SERVICE,
            "project": project,
            "network": f"{project}-mdma-test",
            "volume": f"{project}-ssh-test-archive",
            "controller_container": controller_container,
            "labels": {"mdma.test.role": SERVICE},
        },
        "cleanup": {"status": "retained", "retained": retained},
        "recovery_action": (
            "After verifying the exact project and controller attachment, run: "
            f"python -m testenv.ssh_service teardown {path}"
        ),
    }
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(recovery, stream, indent=2, sort_keys=True)
        stream.write("\n")
    os.chmod(path, 0o600)
    return path


def _unwind_run(
    project: str,
    bind_source: str,
    run_dir: str,
    *,
    run_id: str = "unknown",
    compose_file: str = COMPOSE_FILE,
    controller_container: str | None = None,
    service_host: str = "",
    controller_mode: str = "host",
) -> dict:
    """Remove owned resources after a partial start; keep keys if retained.

    A fully successful removal also drops the run directory so a failed
    provision never leaves generated key material behind. When cleanup is
    uncertain the run directory (and its keys) is kept for recovery.
    """
    record = _teardown_resources(
        project, bind_source, controller_container, compose_file, service_host
    )
    if not record.get("retained"):
        shutil.rmtree(run_dir, ignore_errors=True)
        if os.path.exists(run_dir):
            record["retained"].append(f"run directory {run_dir} could not be removed")
            record["status"] = "retained"
    if record.get("retained"):
        record["recovery_manifest"] = _write_recovery_manifest(
            run_dir,
            run_id=run_id,
            project=project,
            compose_file=compose_file,
            bind_source=bind_source,
            controller_container=controller_container,
            service_host=service_host,
            controller_mode=controller_mode,
            retained=record["retained"],
        )
    return record


def provision(
    compose_file: str = COMPOSE_FILE,
    project: str | None = None,
    controller_mode: str | None = None,
    run_root: str = RUN_ROOT,
    own_container: str | None = None,
) -> dict:
    """Build, start and probe the ssh-test service; return the run manifest.

    ``project`` defaults to ``COMPOSE_PROJECT_NAME``; the test service
    always runs in the ISOLATED ``<project>-ssh-test`` compose project, so
    its teardown can never reach the development environment. In
    ``container`` controller mode the developer container is joined to the
    owned test network and the service DNS name is used as endpoint.
    """
    dev_project = project or os.environ.get("COMPOSE_PROJECT_NAME") or "mdma"
    controller_mode = controller_mode or os.environ.get("TEST_CONTROLLER", "host")
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(4)
    run_suffix = secrets.token_hex(4)
    project = test_project(dev_project, run_suffix)
    service_host = "mdma-ssh-" + secrets.token_hex(5)
    run_dir = os.path.join(run_root, run_id)
    keys_dir = os.path.join(run_dir, "keys")
    os.makedirs(keys_dir, mode=0o700, exist_ok=True)

    host_key = os.path.join(keys_dir, "ssh_host_ed25519_key")
    user_keys = {user: os.path.join(keys_dir, f"id_ed25519_{user}") for user in USERS}
    _generate_key(host_key, f"{project}-ssh-test-host")
    for user, key in user_keys.items():
        _generate_key(key, f"{project}-{user}")

    # Bind sources are resolved on the DAEMON host: map the controller-side
    # run directory explicitly and refuse unverifiable mappings BEFORE any
    # service starts (otherwise the server would start without its keys).
    bind_source = dockerctl.resolve_bind_source(
        os.path.abspath(run_dir), controller_mode
    )

    compose_env = _run_env(project, bind_source, service_host)
    controller_container: str | None = None
    if controller_mode == "container":
        controller_container = (
            own_container
            or os.environ.get("MDMA_CONTROLLER_CONTAINER")
            or socket.gethostname()
        )
    result = _run(
        _compose(compose_file, project) + ["up", "-d", "--build", SERVICE],
        env=compose_env,
        check=False,
    )
    if result.returncode != 0:
        cleanup = _unwind_run(
            project, bind_source, run_dir, run_id=run_id, compose_file=compose_file,
            controller_container=controller_container, service_host=service_host,
            controller_mode=controller_mode,
        )
        recovery = cleanup.get("recovery_manifest")
        if cleanup.get("status") == "retained":
            cleanup_detail = "; cleanup retained: " + ", ".join(cleanup.get("retained", []))
            if recovery:
                cleanup_detail += f"; recovery manifest: {recovery}"
        else:
            cleanup_detail = "; partial-start cleanup completed"
        raise SshServiceError(
            f"starting the ssh-test service failed: {result.stderr.strip()[-500:]}"
            f"{cleanup_detail}"
        )

    # Everything after a successful start must unwind the run resources on
    # failure - a half-provisioned run never escapes.
    network = f"{project}-mdma-test"
    try:
        if controller_mode == "container":
            endpoint = Endpoint(service_host, 22)
            assert controller_container is not None
            joined = _run(
                ["docker", "network", "connect", network, controller_container],
                check=False,
            )
            if joined.returncode != 0 and "already exists in network" not in joined.stderr:
                raise SshServiceError(
                    f"cannot join the developer container to the test network {network}: "
                    f"{joined.stderr.strip()[-300:]}"
                )
        else:
            endpoint = _compose_port(compose_file, project, compose_env)
        _await_banner(endpoint)
    except SshServiceError as exc:
        cleanup = _unwind_run(
            project, bind_source, run_dir, run_id=run_id, compose_file=compose_file,
            controller_container=controller_container, service_host=service_host,
            controller_mode=controller_mode,
        )
        recovery = cleanup.get("recovery_manifest")
        suffix = f"; recovery manifest: {recovery}" if recovery else ""
        raise SshServiceError(str(exc) + suffix) from exc

    with open(host_key + ".pub", encoding="ascii") as stream:
        host_key_pub = stream.read().strip()
    try:
        _verify_generated_host_key(endpoint, host_key_pub)
    except SshServiceError as exc:
        cleanup = _unwind_run(
            project, bind_source, run_dir, run_id=run_id, compose_file=compose_file,
            controller_container=controller_container, service_host=service_host,
            controller_mode=controller_mode,
        )
        recovery = cleanup.get("recovery_manifest")
        suffix = f"; recovery manifest: {recovery}" if recovery else ""
        raise SshServiceError(str(exc) + suffix) from exc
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
        "dev_project": dev_project,
        "project": project,
        "endpoint": {"host": endpoint.host, "port": endpoint.port},
        "service_host": service_host,
        "users": {
            user: {"key": os.path.abspath(key), "shell": ACCOUNTS[user]}
            for user, key in user_keys.items()
        },
        "known_hosts": os.path.abspath(known_hosts),
        "run_dir": os.path.abspath(run_dir),
        "bind_source": bind_source,
        "host_key_public": os.path.abspath(host_key + ".pub"),
        "resources": {
            "service": SERVICE,
            "project": project,
            "network": network,
            "volume": f"{project}-ssh-test-archive",
            "controller_container": controller_container,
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


def _remove_service_containers(
    project: str, run_env: dict[str, str] | None = None, compose_file: str = COMPOSE_FILE
) -> subprocess.CompletedProcess:
    """Stop and remove ONLY the ssh-test service containers of the project."""
    return _run(
        _compose(compose_file, project) + ["rm", "-sf", SERVICE],
        env=run_env or {"COMPOSE_PROJECT_NAME": project},
        check=False,
    )


def _disconnect_controller(
    network: str, controller_container: str | None
) -> subprocess.CompletedProcess | None:
    """Detach the controller's own endpoint before removing the network.

    Docker refuses to remove a network with active endpoints; the
    container join performed during provisioning is recorded in the
    manifest and undone here explicitly.
    """
    if not controller_container:
        return None
    return _run(
        ["docker", "network", "disconnect", network, controller_container],
        check=False,
    )


def _remove_owned_network(network: str) -> subprocess.CompletedProcess:
    return _run(["docker", "network", "rm", network], check=False)


def _remove_owned_volume(volume: str) -> subprocess.CompletedProcess:
    return _run(["docker", "volume", "rm", volume], check=False)


def _teardown_resources(
    project: str,
    bind_source: str = "",
    controller_container: str | None = None,
    compose_file: str = COMPOSE_FILE,
    service_host: str = "",
) -> dict:
    """Targeted removal of the owned test resources, by exact name.

    Never ``compose down -v`` and never ``--remove-orphans``: the test
    project is run-scoped and isolated from the development project, and
    each resource is removed individually so the developer container and
    the home volume are structurally out of reach.
    """
    from .report import utc_now

    network = f"{project}-mdma-test"
    volume = f"{project}-ssh-test-archive"
    run_env = _run_env(project, bind_source, service_host) if bind_source else None
    retained: list[str] = []
    actions: list[str] = []

    service_result = _remove_service_containers(project, run_env, compose_file)
    actions.append(f"compose rm -sf {SERVICE} (project {project})")
    if service_result.returncode != 0 and "not found" not in service_result.stderr.lower():
        retained.append(f"service containers of project {project} (rm failed)")

    disconnected = _disconnect_controller(network, controller_container)
    if disconnected is not None:
        actions.append(f"docker network disconnect {network} {controller_container}")
        disconnect_error = disconnected.stderr.lower()
        if disconnected.returncode != 0 and not any(
            marker in disconnect_error
            for marker in ("not found", "not connected", "endpoint not found")
        ):
            retained.append(f"controller attachment to {network} (disconnect failed)")

    network_result = _remove_owned_network(network)
    actions.append(f"docker network rm {network}")
    if network_result.returncode != 0 and "not found" not in network_result.stderr.lower():
        retained.append(f"network {network} (rm failed)")

    volume_result = _remove_owned_volume(volume)
    actions.append(f"docker volume rm {volume}")
    if volume_result.returncode != 0 and "not found" not in volume_result.stderr.lower():
        retained.append(f"volume {volume} (rm failed)")

    return {
        "status": "retained" if retained else "complete",
        "retained": retained,
        "actions": actions,
        "errors": {
            "service": service_result.stderr.strip()[-300:] if service_result.returncode else "",
            "controller_disconnect": (
                disconnected.stderr.strip()[-300:]
                if disconnected is not None and disconnected.returncode
                else ""
            ),
            "network": network_result.stderr.strip()[-300:] if network_result.returncode else "",
            "volume": volume_result.stderr.strip()[-300:] if volume_result.returncode else "",
        },
        "finished_at": utc_now(),
    }


def teardown(manifest_path: str) -> dict:
    """Remove owned run resources; retain and report anything uncertain."""
    manifest = load_manifest(manifest_path)
    project = manifest["project"]
    resources = manifest.get("resources", {})
    record = _teardown_resources(
        project,
        manifest.get("bind_source", ""),
        resources.get("controller_container"),
        manifest.get("compose_file", COMPOSE_FILE),
        manifest.get("service_host", ""),
    )
    retained = list(record["retained"])
    # Only the owned per-run directory is removed; the run root stays.
    if not retained:
        import shutil

        run_dir = manifest["run_dir"]
        shutil.rmtree(run_dir, ignore_errors=True)
        if os.path.exists(run_dir):
            retained.append(f"run directory {run_dir} could not be removed")
    status = "retained" if retained else "complete"
    return {
        "status": status,
        "retained": retained,
        "actions": record["actions"],
        "finished_at": record["finished_at"],
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: provision, probe and safely tear down the service."""
    parser = argparse.ArgumentParser(
        prog="testenv.ssh_service",
        description="Provision and own the minimal helper-free SSH test service",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    provision_parser = sub.add_parser("provision", help="build, start and probe the service")
    provision_parser.add_argument("--controller", choices=("host", "container"), default=None)
    provision_parser.add_argument("--project", default=None, help="development project name")
    provision_parser.add_argument("--run-root", default=RUN_ROOT)

    teardown_parser = sub.add_parser("teardown", help="remove the owned run resources")
    teardown_parser.add_argument("manifest", help="path to the run manifest")

    probe_parser = sub.add_parser("probe", help="probe accounts, shells and helper absence")
    probe_parser.add_argument("manifest", help="path to the run manifest")

    args = parser.parse_args(argv)
    if args.command == "provision":
        manifest = provision(
            project=args.project,
            controller_mode=args.controller,
            run_root=args.run_root,
        )
        print(manifest["manifest_path"])
        print(f"project: {manifest['project']} (isolated from {manifest['dev_project']})")
        print(f"endpoint: {manifest['endpoint']['host']}:{manifest['endpoint']['port']}")
        return 0
    if args.command == "teardown":
        record = teardown(args.manifest)
        print(f"cleanup: {record['status']}")
        for item in record["retained"]:
            print(f"  retained: {item}")
        return 0 if record["status"] == "complete" else 1
    manifest = load_manifest(args.manifest)
    failures = [r for r in probe_server(manifest) if r["status"] != "passed"]
    for result in probe_server(manifest):
        print(f"{result['id']}: {result['status']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
