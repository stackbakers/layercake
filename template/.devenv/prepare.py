#!/usr/bin/env python3
"""Provide machine-specific Compose values to make and VS Code."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


def bind(source, target, read_only=True):
    return {"type": "bind", "source": str(source).replace("$", "$$"),
            "target": target, "read_only": read_only,
            "bind": {"create_host_path": False}}


def enabled(name):
    value = os.environ.get(name, "auto")
    if value not in {"auto", "on", "off"}:
        raise ValueError(f"{name} erwartet auto, on oder off")
    return value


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


def x11(local):
    display = os.environ.get("DISPLAY", "")
    match = re.fullmatch(r"(?:unix)?:([0-9]+)(?:\.[0-9]+)?", display)
    if not match or not Path("/tmp/.X11-unix", "X" + match[1]).is_socket():
        return None
    try:
        cookies = subprocess.run(["xauth", "nlist", display], capture_output=True, check=True).stdout
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    if not cookies.strip():
        return None
    # Allow the selected display cookie to match the container hostname.
    records = b"".join(b"ffff" + line[4:] + b"\n" for line in cookies.splitlines() if line)
    with tempfile.TemporaryDirectory(dir=local) as temp:
        cookie = Path(temp) / "Xauthority"
        subprocess.run(["xauth", "-f", str(cookie), "nmerge", "-"],
                       input=records, capture_output=True, check=True)
        atomic_write(local / "Xauthority", cookie.read_bytes())
    return ":" + display.split(":", 1)[1]


def prepare():
    uid, gid = os.getuid(), os.getgid()
    if uid == 0:
        raise ValueError("Bitte als normaler Entwicklungsbenutzer ausführen")
    os.umask(0o077)
    local = Path(".local")
    if local.is_symlink():
        raise ValueError(".local darf kein Symlink sein")
    local.mkdir(exist_ok=True)
    credentials = local / "desktop"
    if credentials.is_symlink():
        raise ValueError(".local/desktop darf kein Symlink sein")
    credentials.mkdir(exist_ok=True)
    args = {"DEV_UID": str(uid), "DEV_GID": str(gid)}
    env = {}
    volumes = []
    dev = {"build": {"args": args}, "environment": env, "volumes": volumes}
    ssh = enabled("DEVENV_SSH")
    agent = socket_path(os.environ.get("SSH_AUTH_SOCK"))
    if ssh != "off" and agent:
        volumes.append(bind(agent, "/run/host-ssh-agent"))
        env["SSH_AUTH_SOCK"] = "/run/host-ssh-agent"
    elif ssh == "on":
        raise ValueError("DEVENV_SSH=on benötigt einen gültigen SSH_AUTH_SOCK")

    desktop = enabled("DEVENV_X11")
    display = x11(credentials) if desktop != "off" else None
    if display:
        volumes.extend([bind("/tmp/.X11-unix", "/tmp/.X11-unix"),
                        bind(credentials.resolve(), "/run/devenv-x11")])
        env.update(DISPLAY=display, XAUTHORITY="/run/devenv-x11/Xauthority")
    elif desktop == "on":
        raise ValueError("DEVENV_X11=on benötigt ein lokales DISPLAY, den X11-Socket und ein lesbares xauth-Cookie")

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


if __name__ == "__main__":
    try:
        prepare()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"devenv: {error}") from None
