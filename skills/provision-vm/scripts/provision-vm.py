#!/usr/bin/env python3
"""Start persistent QEMU sibling containers; no third-party Python dependencies."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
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
        raise argparse.ArgumentTypeError("Name: 1–63 Kleinbuchstaben/Ziffern/_/-, Beginn alphanumerisch")
    return value


def positive(value):
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("Positive ganze Zahl erforderlich")
    return int(value)


def size(value):
    value = value.upper()
    if not re.fullmatch(r"[1-9][0-9]*[MGT]", value):
        raise argparse.ArgumentTypeError("Größe als positive Zahl mit M, G oder T angeben")
    return value


def project_name(root):
    value = os.environ.get("COMPOSE_PROJECT_NAME")
    if value is None and (root / ".env").is_file():
        for line in (root / ".env").read_text().splitlines():
            if line.startswith("COMPOSE_PROJECT_NAME="):
                value = line.split("=", 1)[1]
                break
    if not value:
        raise ValueError("Projektname fehlt. Zuerst auf dem Host make init ausführen.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", value):
        raise ValueError("Ungültiger Projektname: Kleinbuchstaben, Ziffern, _ oder -, Beginn alphanumerisch.")
    return value


def iso_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or not parsed.path.lower().endswith(".iso")
            or any(char.isspace() for char in value)):
        raise argparse.ArgumentTypeError("ISO benötigt eine HTTPS-URL ohne Zugangsdaten, Query oder Fragment.")
    return value


def configuration(args, project, image):
    return {
        "name": project,
        "services": {
            "qemu": {
                "image": image,
                "container_name": project,
                "environment": {
                    "BOOT": args.iso or args.os, "CPU_CORES": str(args.cpus),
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
        raise ValueError(result.stderr.strip() or result.stdout.strip() or "Docker-Aufruf fehlgeschlagen")
    return result


def ensure_daemon():
    context = docker("context", "inspect").stdout
    endpoint = json.loads(context)[0]["Endpoints"]["docker"]["Host"]
    endpoint = os.environ.get("DOCKER_HOST", endpoint)
    if os.environ.get("DOCKER_CONTEXT"):
        endpoint = json.loads(context)[0]["Endpoints"]["docker"]["Host"]
    if not endpoint.startswith("unix://"):
        raise ValueError("Nur ein lokaler Docker-Daemon über Unix-Socket wird unterstützt.")
    info = json.loads(docker("info", "--format", "{{json .}}").stdout)
    if info.get("OSType") != "linux" or info.get("Architecture") not in {"x86_64", "amd64"}:
        raise ValueError("Die VM benötigt einen Linux-x86_64-Docker-Host mit KVM.")
    docker("compose", "version")


def ensure_resources(project, existing_config):
    containers = docker("container", "ls", "-a", "--format", "{{json .}}").stdout
    for line in containers.splitlines():
        container = json.loads(line)
        if container["Names"] == project:
            details = json.loads(docker("container", "inspect", project).stdout)[0]
            labels = details["Config"].get("Labels") or {}
            if not existing_config or labels.get("com.docker.compose.project") != project or labels.get("com.docker.compose.service") != "qemu":
                raise ValueError(f"Containername bereits anderweitig belegt: {project}")
    # Do not adopt storage/networks belonging to another project, even on retries.
    for kind, suffix, label in (("volume", "storage", "volume"), ("network", "default", "network")):
        resource = f"{project}_{suffix}"
        resources = docker(kind, "ls", "--format", "{{.Name}}").stdout.splitlines()
        if resource in resources:
            details = json.loads(docker(kind, "inspect", resource).stdout)[0]
            labels = details.get("Labels") or {}
            if not existing_config or labels.get("com.docker.compose.project") != project or labels.get(f"com.docker.compose.{label}") != suffix:
                raise ValueError(f"VM-Ressource bereits anderweitig belegt: {resource}")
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
        raise ValueError("Unter diesem VM-Namen liegt eine andere Konfiguration. Einen neuen Namen wählen.")
    return existing


@contextmanager
def provision_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file: unlinking it could let contenders lock different inodes.
    with (path.parent / ".provision.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Diese VM wird bereits provisioniert. Nach Abschluss erneut versuchen.") from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("os", choices=sorted(OPERATING_SYSTEMS))
    parser.add_argument("--iso", type=iso_url, help="Festes HTTPS-Installationsmedium statt automatischer OS-Auswahl")
    parser.add_argument("--name", type=name)
    parser.add_argument("--cpus", type=positive, default=2)
    parser.add_argument("--ram", type=size, default="4G")
    parser.add_argument("--disk", type=size, default="64G")
    parser.add_argument("--port", type=positive, default=8006)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.port > 65535:
        parser.error("Port muss zwischen 1 und 65535 liegen")
    root = globals().get('PROJECT_ROOT', Path(os.environ.get('DEVENV_PROJECT_ROOT', Path(__file__).absolute().parents[4])))
    try:
        project = f"{project_name(root)}-vm-{args.name or args.os}"
        path = root / ".local" / "vms" / (args.name or args.os) / "compose.json"
        image = os.environ.get("QEMU_IMAGE", DEFAULT_IMAGE)
        if not image or any(char.isspace() for char in image):
            raise ValueError("QEMU_IMAGE muss eine gültige, nicht leere Image-Referenz sein.")
        config = configuration(args, project, image)
        check_config(path, config)
        command = ["docker", "compose", "-p", project, "-f", str(path)]
        print(json.dumps(config, indent=2), flush=True)
        if args.dry_run:
            print("Vorschau: keine Dateien oder Docker-Ressourcen geändert.")
            print("Voraussetzung: lokaler Linux-x86_64-Daemon mit /dev/kvm und /dev/net/tun.")
            return 0
        ensure_daemon()
        with provision_lock(path):
            # Recheck after acquiring the lock; another invocation may have saved
            # a configuration while this one was checking the daemon.
            existing = check_config(path, config)
            ensure_resources(project, existing)
            if not existing:
                save_config(path, config)
            result = subprocess.run([*command, "up", "-d"], check=False)
            if result.returncode:
                raise ValueError("VM-Start fehlgeschlagen. Host-Geräte, freien Port und Compose-Logs prüfen; Speicher bleibt erhalten.")
        print(f"VM-Container gestartet. Konsole nach Abschluss der Downloads: http://127.0.0.1:{args.port}/ (auf dem Host).")
        print("Das Betriebssystem anschließend über die Browser-Konsole installieren.")
        for action in ("ps", "logs", "stop", "down"):
            print(shlex.join([*command, action]))
        print("down erhält das Datenvolume; kein down -v ohne Löschfreigabe.")
        return 0
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
