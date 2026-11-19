#!/usr/bin/env python3
"""Prepare and apply machine-specific Compose settings."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


def bind(source, target, read_only=True):
    return {"type": "bind", "source": str(source).replace("$", "$$"),
            "target": target, "read_only": read_only,
            "bind": {"create_host_path": False}}


def socket_path(value):
    return Path(value).resolve() if value and Path(value).is_socket() else None


def atomic_write(path, contents):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Unerwarteter lokaler Pfad: {path}")
    if path.is_file() and path.read_bytes() == contents:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        output.write(contents)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def private_directory(path, uid):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        raise ValueError(f"Unsicheres X11-Verzeichnis: {path}")


def desktop_directory(uid):
    project = Path.cwd()
    project_id = hashlib.sha256(os.fsencode(project)).hexdigest()
    directory = Path("/tmp", f"devenv-x11-{uid}-{project_id}")
    resolved = directory.resolve()
    if resolved == project or project in resolved.parents:
        raise ValueError("Das X11-Verzeichnis muss außerhalb des Projekts liegen")
    return directory


def cleanup_x11(compose):
    legacy = Path(".local/desktop")
    if legacy.parent.is_symlink() or legacy.is_symlink():
        raise ValueError("Der bisherige X11-Pfad darf kein Symlink sein")
    uid = os.getuid()
    credentials = desktop_directory(uid)
    if credentials.exists() or credentials.is_symlink():
        private_directory(credentials, uid)
    candidates = [directory for directory in (legacy, credentials)
                  if (directory / "Xauthority").is_file()]
    if not candidates:
        return

    containers = subprocess.check_output([*compose, "ps", "--quiet", "dev"], text=True).split()
    if not containers:
        return
    output = subprocess.check_output(
        ["docker", "inspect", "--format", "{{json .Mounts}}", *containers], text=True)
    mounted = {Path(mount["Source"]) for line in output.splitlines()
               for mount in json.loads(line) if mount["Type"] == "bind"}
    for directory in candidates:
        if directory.resolve() not in mounted:
            (directory / "Xauthority").unlink(missing_ok=True)


def x11(credentials, uid):
    display = os.environ.get("DISPLAY", "")
    match = re.fullmatch(r"(unix|localhost|127\.0\.0\.1|\[::1\])?:(\d+)(\.\d+)?", display)
    if not match:
        return None
    host, number, screen = match.groups()
    local = host in (None, "unix")
    auth_display = display
    if local:
        if not Path("/tmp/.X11-unix", "X" + number).is_socket():
            return None
        display = f":{number}{screen or ''}"
    else:
        # Read the project's network mode before generating the machine override.
        config = subprocess.check_output(["docker", "compose", "-f", "compose.yaml", "config",
                                          "--no-env-resolution", "--format", "json", "dev"])
        if json.loads(config)["services"]["dev"].get("network_mode") != "host":
            return None
        auth_display = f"unix:{number}{screen or ''}"
    try:
        cookies = subprocess.run(["xauth", "nlist", auth_display], capture_output=True, check=True).stdout
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    if not cookies.strip():
        return None
    # Allow the selected display cookie to match the container hostname.
    records = b"".join(b"ffff" + line[4:] + b"\n" for line in cookies.splitlines() if line)
    credentials.mkdir(mode=0o700, exist_ok=True)
    private_directory(credentials, uid)
    with tempfile.TemporaryDirectory(dir=credentials) as temp:
        cookie = Path(temp) / "Xauthority"
        try:
            subprocess.run(["xauth", "-f", str(cookie), "nmerge", "-"],
                           input=records, capture_output=True, check=True)
        except (FileNotFoundError, subprocess.CalledProcessError):
            return None
        atomic_write(credentials / "Xauthority", cookie.read_bytes())
    return display


def prepare(local):
    uid, gid = os.getuid(), os.getgid()
    args = {"DEV_UID": str(uid), "DEV_GID": str(gid)}
    env = {}
    volumes = []
    dev = {"build": {"args": args}, "environment": env, "volumes": volumes}
    agent = socket_path(os.environ.get("SSH_AUTH_SOCK"))
    if agent:
        volumes.append(bind(agent, "/run/host-ssh-agent"))
        env["SSH_AUTH_SOCK"] = "/run/host-ssh-agent"

    credentials = desktop_directory(uid)
    display = x11(credentials, uid)
    if display:
        if display.startswith(":"):
            volumes.append(bind("/tmp/.X11-unix", "/tmp/.X11-unix"))
        volumes.append(bind(credentials, "/run/devenv-x11"))
        env.update(DISPLAY=display, XAUTHORITY="/run/devenv-x11/Xauthority")

    docker = os.environ.get("DEVENV_DOCKER_SOCKET", "")
    if docker:
        path = socket_path(docker)
        if path is None:
            raise ValueError("DEVENV_DOCKER_SOCKET muss auf einen lokalen Docker-Socket zeigen")
        volumes.append(bind(path, "/var/run/docker.sock", read_only=False))
        dev["group_add"] = [str(path.stat().st_gid)]
        env["DEVENV_PROVISION_VM"] = "1"

    override = {"services": {"base": {"build": {"args": args}}, "dev": dev}}
    atomic_write(local / "compose.json", (json.dumps(override, indent=2) + "\n").encode())


def start(compose):
    # The nested mount needs a directory in the host workspace.
    legacy = Path(".local/desktop")
    if legacy.is_symlink():
        raise ValueError("Der bisherige X11-Pfad darf kein Symlink sein")
    legacy.mkdir(exist_ok=True)
    image = subprocess.check_output([*compose, "config", "--images", "dev"], text=True).strip()
    inspect = subprocess.run(["docker", "image", "inspect", image],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if inspect.returncode:
        subprocess.run([*compose, "build", "dev"], check=True)
    subprocess.run([*compose, "up", "-d", "--no-build", "--pull", "never", "dev"], check=True)
    cleanup_x11(compose)


def run(action, compose):
    if os.getuid() == 0:
        raise ValueError("Bitte als normaler Entwicklungsbenutzer ausführen")
    os.umask(0o077)
    local = Path(".local")
    if local.is_symlink():
        raise ValueError(".local darf kein Symlink sein")
    local.mkdir(exist_ok=True)
    commands = {
        "build": ["build", "dev"],
        "rebuild": ["build", "--pull", "--no-cache", "dev"],
        "config": ["config", "--quiet"],
    }
    if action not in ("prepare", "up", *commands) or (action != "prepare" and not compose):
        raise ValueError("Ungültiger Aufruf für die Compose-Vorbereitung")
    # Keep the lock file in place so all invocations lock the same inode.
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(local / "compose.lock", flags, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prepare(local)
        if action == "up":
            start(compose)
        elif action != "prepare":
            subprocess.run([*compose, *commands[action]], check=True)


if __name__ == "__main__":
    try:
        action = sys.argv[1] if len(sys.argv) > 1 else "prepare"
        run(action, sys.argv[2:])
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode if error.returncode > 0 else 128 - error.returncode) from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"devenv: {error}") from None
