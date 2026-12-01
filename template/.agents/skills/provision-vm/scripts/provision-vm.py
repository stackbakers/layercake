#!/usr/bin/env python3
"""Start persistent QEMU sibling containers; no third-party Python dependencies."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

# qemus/qemu v7.50, Docker Hub release digest verified 2026-10-11.
DEFAULT_IMAGE = "docker.io/qemux/qemu:7.50@sha256:e7f6fda52503a546fd649670ba46e4bc23dc6dcef275bc3fac48877fbbc430df"
OPERATING_SYSTEMS = {
    "alma", "alpine", "arch", "cachy", "centos", "debian", "fedora",
    "gentoo", "kali", "kubuntu", "mint", "manjaro", "mx", "nixos",
    "suse", "rocky", "slack", "tails", "ubuntu", "ubuntus", "xubuntu",
    "zima", "zorin",
}


def name(value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", value):
        raise argparse.ArgumentTypeError("Use 1–63 lowercase letters, digits, underscores or hyphens, starting with a letter or digit")
    return value


def positive(value):
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("A positive integer is required")
    return int(value)


def size(value):
    value = value.upper()
    if not re.fullmatch(r"[1-9][0-9]*[MGT]", value):
        raise argparse.ArgumentTypeError("Specify a positive size followed by M, G or T")
    return value


def project_name(root):
    value = os.environ.get("COMPOSE_PROJECT_NAME")
    if value is None and (root / ".env").is_file():
        for line in (root / ".env").read_text().splitlines():
            if line.startswith("COMPOSE_PROJECT_NAME="):
                value = line.split("=", 1)[1]
                break
    if not value:
        raise ValueError("Missing project name. Run make up on the host first.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", value):
        raise ValueError("Invalid project name. Use lowercase letters, digits, underscores or hyphens, starting with a letter or digit.")
    return value


def boot_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or any(char.isspace() or ord(char) < 32 for char in value)):
        raise argparse.ArgumentTypeError("Expected an HTTPS URL without credentials, query or fragment.")
    return value


def iso_url(value):
    if not urlsplit(boot_url(value)).path.lower().endswith(".iso"):
        raise argparse.ArgumentTypeError("--iso requires an ISO file.")
    return value


def configuration(args, project, image):
    return {
        "name": project,
        "services": {
            "qemu": {
                "image": image,
                "container_name": project,
                "environment": {
                    "BOOT": (args.boot_url or args.os).replace("$", "$$"), "CPU_CORES": str(args.cpus),
                    "RAM_SIZE": args.ram, "DISK_SIZE": args.disk,
                },
                "devices": ["/dev/kvm:/dev/kvm", "/dev/net/tun:/dev/net/tun"],
                "cap_add": ["NET_ADMIN"],
                "ports": [f"127.0.0.1:{args.port}:8006"],
                "volumes": ["storage:/storage"],
                "restart": "no",
                "stop_grace_period": "2m",
            }
        },
        "volumes": {"storage": {"name": f"{project}_storage"}},
    }


def docker(*args, check=True):
    result = subprocess.run(["docker", *args], text=True, capture_output=True)
    if check and result.returncode:
        raise ValueError(result.stderr.strip() or result.stdout.strip() or "Docker command failed")
    return result


def ensure_daemon():
    context = docker("context", "inspect").stdout
    endpoint = json.loads(context)[0]["Endpoints"]["docker"]["Host"]
    endpoint = os.environ.get("DOCKER_HOST", endpoint)
    if os.environ.get("DOCKER_CONTEXT"):
        endpoint = json.loads(context)[0]["Endpoints"]["docker"]["Host"]
    if not endpoint.startswith("unix://"):
        raise ValueError("Only a local Docker daemon accessed through a Unix socket is supported.")
    info = json.loads(docker("info", "--format", "{{json .}}").stdout)
    if info.get("OSType") != "linux" or info.get("Architecture") not in {"x86_64", "amd64"}:
        raise ValueError("The VM requires a Linux x86_64 Docker host with KVM.")
    docker("compose", "version")


def ensure_resources(project, existing_config):
    containers = docker("container", "ls", "-a", "--format", "{{json .}}").stdout
    for line in containers.splitlines():
        container = json.loads(line)
        if container["Names"] == project:
            details = json.loads(docker("container", "inspect", project).stdout)[0]
            labels = details["Config"].get("Labels") or {}
            if not existing_config or labels.get("com.docker.compose.project") != project or labels.get("com.docker.compose.service") != "qemu":
                raise ValueError(f"Container name is already in use: {project}")
    # Do not adopt storage/networks belonging to another project, even on retries.
    for kind, suffix, label in (("volume", "storage", "volume"), ("network", "default", "network")):
        resource = f"{project}_{suffix}"
        resources = docker(kind, "ls", "--format", "{{.Name}}").stdout.splitlines()
        if resource in resources:
            details = json.loads(docker(kind, "inspect", resource).stdout)[0]
            labels = details.get("Labels") or {}
            if not existing_config or labels.get("com.docker.compose.project") != project or labels.get(f"com.docker.compose.{label}") != suffix:
                raise ValueError(f"VM resource is already in use: {resource}")
    # Host port conflicts are checked by the daemon, including non-Docker listeners.


def save_config(path, config):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(config, stream, indent=2)
        stream.write("\n")
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def check_config(path, config):
    existing = path.is_file()
    if existing and json.loads(path.read_text()) != config:
        raise ValueError("This VM name already has a different configuration. Choose a new name.")
    return existing


@contextmanager
def provision_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file: unlinking it could let contenders lock different inodes.
    with (path.parent / ".provision.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("This VM is already being provisioned. Retry when provisioning finishes.") from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def run_test_vm(args, project, path, config):
    command = ["docker", "compose", "-p", project, "-f", str(path)]
    # A fresh project and directory per invocation, even for two identical tests.
    ensure_resources(project, existing_config=False)
    path.parent.mkdir(parents=True, exist_ok=False, mode=0o700)
    save_config(path, config)
    cleanup = [*command, "down", "--volumes"]
    print("Clean up this test VM with " + shlex.join(cleanup), flush=True)
    try:
        subprocess.run([*command, "up", "-d"], check=True)
        address = docker("port", project, "8006/tcp").stdout.strip()
        env = {**os.environ, "PROVISION_VM_CONTAINER": project,
               "PROVISION_VM_CONSOLE": f"http://{address}/", "PROVISION_VM_COMPOSE_FILE": str(path)}
        result = subprocess.run(args.test_command, env=env)
        return result.returncode if result.returncode >= 0 else 128 - result.returncode
    finally:
        # Compose may already have created the network or disk when up fails.
        try:
            ensure_resources(project, existing_config=True)
            # Use the original model even if the test edited its local Compose file.
            subprocess.run(["docker", "compose", "-p", project, "-f", "-", "down", "--volumes"],
                           input=json.dumps(config), text=True, check=True)
        except (ValueError, OSError, subprocess.CalledProcessError):
            save_config(path, config)
            raise
        shutil.rmtree(path.parent)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("os", type=name, help="QEMU boot shorthand, or guest name when using an image URL")
    media = parser.add_mutually_exclusive_group()
    media.add_argument("--boot-url", type=boot_url, help="HTTPS boot media for qemux/qemu, such as a QCOW2 image")
    media.add_argument("--iso", dest="boot_url", type=iso_url, help="Explicit HTTPS installer ISO to override automatic OS selection")
    parser.add_argument("--name", type=name)
    parser.add_argument("--cpus", type=positive, default=2)
    parser.add_argument("--ram", type=size, default="4G")
    parser.add_argument("--disk", type=size, default="64G")
    parser.add_argument("--port", type=positive)
    parser.add_argument("--test-command", nargs=argparse.REMAINDER,
                        help="Test program and arguments. The VM is removed even if the test fails")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.boot_url and args.os not in OPERATING_SYSTEMS and not os.environ.get("QEMU_IMAGE"):
        parser.error("Unknown boot shorthand for the default image. Use --boot-url for other guests.")
    if args.test_command == []:
        parser.error("--test-command requires a test program")
    if args.port is None:
        args.port = "" if args.test_command else 8006
    if args.port and args.port > 65535:
        parser.error("Port must be between 1 and 65535")
    root = globals().get('PROJECT_ROOT', Path(os.environ.get('DEVENV_PROJECT_ROOT', Path(__file__).absolute().parents[4])))
    try:
        prefix = project_name(root)
        if args.test_command:
            run_id = secrets.token_hex(10)
            project = f"{prefix}-vmtest-{run_id}"
            path = root / ".local" / "vm-tests" / run_id / "compose.json"
        else:
            project = f"{prefix}-vm-{args.name or args.os}"
            path = root / ".local" / "vms" / (args.name or args.os) / "compose.json"
        image = os.environ.get("QEMU_IMAGE", DEFAULT_IMAGE)
        if not image or any(char.isspace() for char in image):
            raise ValueError("QEMU_IMAGE must be a valid, nonempty image reference.")
        config = configuration(args, project, image)
        check_config(path, config)
        command = ["docker", "compose", "-p", project, "-f", str(path)]
        print(json.dumps(config, indent=2), flush=True)
        if args.dry_run:
            print("Preview only. No files or Docker resources have changed.")
            print("Requires a local Linux x86_64 daemon with /dev/kvm and /dev/net/tun.")
            return 0
        ensure_daemon()
        if args.test_command:
            return run_test_vm(args, project, path, config)
        with provision_lock(path):
            # Recheck after acquiring the lock; another invocation may have saved
            # a configuration while this one was checking the daemon.
            existing = check_config(path, config)
            ensure_resources(project, existing)
            if not existing:
                save_config(path, config)
            result = subprocess.run([*command, "up", "-d"], check=False)
            if result.returncode:
                raise ValueError("VM startup failed. Check host devices, port availability and Compose logs. Storage has been preserved.")
        print(f"VM container started. After downloads finish, open http://127.0.0.1:{args.port}/ on the host.")
        print("Verify the guest from the console. Installer media requires you to install the guest OS.")
        for action in ("ps", "logs", "stop", "down"):
            print(shlex.join([*command, action]))
        print("down preserves the data volume. Using down -v requires explicit approval to delete it.")
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    # Allow CI cancellation to unwind the test fixture and run its finally block.
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    sys.exit(main())
