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


EDITOR_COOKIE_STAGE = Path("/run/devenv-editor-cookies")
SESSION_X11 = Path("/run/devenv-ssh-x11")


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


def outside_workspace(path):
    project = Path.cwd()
    resolved = path.resolve()
    if resolved == project or project in resolved.parents:
        raise ValueError("Das X11-Verzeichnis muss außerhalb des Projekts liegen")
    return path


def project_runtime_directory(parent, prefix, uid):
    project = Path.cwd()
    project_id = hashlib.sha256(os.fsencode(project)).hexdigest()
    return outside_workspace(Path(parent, f"{prefix}-{uid}-{project_id}"))


def desktop_directory(uid):
    return project_runtime_directory("/tmp", "devenv-x11", uid)


def editor_directory(uid):
    return project_runtime_directory("/dev/shm", "devenv-editor-x11", uid)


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


def x11_cookie(display):
    try:
        cookies = subprocess.run(["xauth", "nlist", display], capture_output=True, check=True).stdout
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    if not cookies.strip():
        return None
    # Allow the selected display cookie to match the container hostname.
    records = b"".join(b"ffff" + line[4:] + b"\n" for line in cookies.splitlines() if line)
    with tempfile.TemporaryDirectory(prefix="devenv-xauth-", dir=outside_workspace(Path("/tmp"))) as temp:
        cookie = Path(temp) / "Xauthority"
        try:
            subprocess.run(["xauth", "-f", str(cookie), "nmerge", "-"],
                           input=records, capture_output=True, check=True)
        except (FileNotFoundError, subprocess.CalledProcessError):
            return None
        return cookie.read_bytes() if cookie.is_file() else None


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

    # A stable source keeps the editor's staged cookies available after a rebuild.
    editor_cookies = editor_directory(uid)
    editor_cookies.mkdir(mode=0o700, exist_ok=True)
    private_directory(editor_cookies, uid)
    volumes.append(bind(editor_cookies, str(EDITOR_COOKIE_STAGE)))

    display = os.environ.get("DISPLAY", "")
    desktop = desktop_display(display)
    if desktop:
        cookie = x11_cookie(display)
        if cookie:
            credentials = desktop_directory(uid)
            credentials.mkdir(mode=0o700, exist_ok=True)
            private_directory(credentials, uid)
            atomic_write(credentials / "Xauthority", cookie)
            volumes.extend([bind("/tmp/.X11-unix", "/tmp/.X11-unix"),
                            bind(credentials, "/run/devenv-x11")])
            env.update(DISPLAY=f":{desktop[1]}{desktop[2] or ''}",
                       XAUTHORITY="/run/devenv-x11/Xauthority")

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


def ssh_display(display):
    remote = re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\]):([0-9]{1,5})(\.[0-9]+)?", display)
    if not remote or int(remote[1]) > 65535 - 6000:
        return None
    return remote


def desktop_display(display):
    desktop = re.fullmatch(r"(?:unix)?:([0-9]+)(\.[0-9]+)?", display)
    if desktop and Path("/tmp/.X11-unix", "X" + desktop[1]).is_socket():
        return desktop
    return None


def ssh_cookie(display, compose):
    remote = ssh_display(display)
    if not remote:
        return None
    config = subprocess.check_output([*compose, "config", "--no-env-resolution",
                                      "--format", "json", "dev"])
    if json.loads(config)["services"]["dev"].get("network_mode") != "host":
        return None

    # OpenSSH stores loopback display cookies under the Unix display name.
    return x11_cookie(f"unix:{remote[1]}{remote[2] or ''}")


def upload_cookie(compose, authority, cookie):
    subprocess.run(
        [*compose, "exec", "-T", "dev", "sh", "-ec",
         'umask 077; file=$(mktemp "${1%/*}/.Xauthority.XXXXXXXXXX"); '
         'trap \'rm -f -- "$file"\' EXIT; cat > "$file"; mv -fT -- "$file" "$1"',
         "devenv-x11", str(authority)],
        input=cookie, check=True,
    )


def prepare_editor(compose):
    display = os.environ.get("DISPLAY", "")
    desktop = desktop_display(display)
    if not (desktop or ssh_display(display)):
        return
    cookie = x11_cookie(display) if desktop else ssh_cookie(display, compose)
    name = f"editor-{display}"
    directory = editor_directory(os.getuid())
    private_directory(directory, os.getuid())
    authority = SESSION_X11 / name
    if cookie:
        atomic_write(directory / name, cookie)
        # An already-running container may not run the post-start hook again.
        upload_cookie(compose, authority, cookie)
    elif (directory / name).exists():
        (directory / name).unlink()
        subprocess.run([*compose, "exec", "-T", "dev", "rm", "-f", "--", str(authority)], check=True)


def restore_editor_cookie():
    display = os.environ.get("DISPLAY", "")
    if not (ssh_display(display) or desktop_display(display)):
        return
    name = f"editor-{display}"
    source = EDITOR_COOKIE_STAGE / name
    try:
        cookie = source.read_bytes()
    except FileNotFoundError:
        return
    except PermissionError:
        # The host and image may use different UIDs. Only the read needs root.
        result = subprocess.run(["sudo", "-n", "sh", "-c",
                                 'if [ -f "$1" ]; then cat -- "$1"; fi',
                                 "devenv-x11", str(source)], check=True, stdout=subprocess.PIPE)
        cookie = result.stdout
    if cookie:
        os.umask(0o077)
        atomic_write(SESSION_X11 / name, cookie)


def session(action, compose):
    options = []
    display = os.environ.get("DISPLAY", "")
    cookie = ssh_cookie(display, compose)
    if cookie:
        number = int(ssh_display(display)[1])
        authority = SESSION_X11 / f"Xauthority-{os.getuid()}-{number}"
        upload_cookie(compose, authority, cookie)
        options = ["-e", f"DISPLAY={display}", "-e", f"XAUTHORITY={authority}"]
    command = (["tmux", "new-session", "-A", "-s", "dev"] if action == "tmux"
               else ["sh", "-c", 'exec "$SHELL" -i'])
    os.execvp(compose[0], [*compose, "exec", *options, "dev", *command])


def run(action, compose):
    if action == "editor-x11":
        restore_editor_cookie()
        return
    if os.getuid() == 0:
        raise ValueError("Bitte als normaler Entwicklungsbenutzer ausführen")
    os.umask(0o077)
    if action in ("tmux", "shell", "editor") and compose:
        if action == "editor":
            prepare_editor(compose)
        else:
            session(action, compose)
        return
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
