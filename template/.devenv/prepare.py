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


DESKTOP_AUTHORITY = Path("/run/devenv-x11/Xauthority")
KVM_DEVICE = Path("/dev/kvm")
SESSION_X11 = Path("/run/devenv-ssh-x11")


def bind(source, target, read_only=True):
    return {"type": "bind", "source": str(source).replace("$", "$$"),
            "target": target, "read_only": read_only,
            "bind": {"create_host_path": False}}


def socket_path(value):
    return Path(value).resolve() if value and Path(value).is_socket() else None


def atomic_write(path, contents):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Unexpected local path: {path}")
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
        raise ValueError(f"Unsafe X11 directory: {path}")


def outside_workspace(path):
    project = Path.cwd()
    resolved = path.resolve()
    if resolved == project or project in resolved.parents:
        raise ValueError("The X11 directory must be outside the project")
    return path


def project_runtime_directory(parent, prefix, uid):
    project = Path.cwd()
    project_id = hashlib.sha256(os.fsencode(project)).hexdigest()
    return outside_workspace(Path(parent, f"{prefix}-{uid}-{project_id}"))


def desktop_directory(uid):
    return project_runtime_directory(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "devenv-x11", uid)


def legacy_editor_directory(uid):
    return project_runtime_directory("/dev/shm", "devenv-editor-x11", uid)


def cleanup_x11(compose):
    legacy = Path(".local/desktop")
    if legacy.parent.is_symlink() or legacy.is_symlink():
        raise ValueError("The existing X11 path cannot be a symlink")
    uid = os.getuid()
    credentials = desktop_directory(uid)
    if credentials.exists() or credentials.is_symlink():
        private_directory(credentials, uid)
    candidates = [directory / "Xauthority" for directory in (legacy, credentials)
                  if (directory / "Xauthority").is_file()]
    stage = legacy_editor_directory(uid)
    if stage.exists() or stage.is_symlink():
        private_directory(stage, uid)
        candidates.extend(stage.glob("editor-*"))
    if not candidates:
        return

    mounts = running_bind_mounts(compose)
    if mounts is None:
        return
    mounted = {Path(mount["Source"]) for mount in mounts}
    for cookie in candidates:
        if cookie.parent.resolve() not in mounted:
            cookie.unlink(missing_ok=True)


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


def running_bind_mounts(compose):
    containers = subprocess.check_output([*compose, "ps", "--quiet", "dev"], text=True).split()
    if not containers:
        return None
    output = subprocess.check_output(
        ["docker", "inspect", "--format", "{{json .Mounts}}", *containers], text=True)
    return [mount for line in output.splitlines()
            for mount in json.loads(line) if mount["Type"] == "bind"]


def ssh_relay(checkout, *, create=True):
    # The installed editor shell uses this file without the host runtime modules.
    from ssh_agent import Relay

    try:
        return Relay.for_checkout(checkout, create=create)
    except (OSError, ValueError) as error:
        print(f"devenv: Cannot prepare SSH agent forwarding: {error}", file=sys.stderr)
        return None


def update_ssh_agent(checkout, *, clear=False):
    relay = ssh_relay(checkout, create=False)
    if relay is not None:
        try:
            if clear:
                relay.clear()
            else:
                relay.refresh(os.environ.get("SSH_AUTH_SOCK"))
        except (OSError, ValueError) as error:
            operation = "clear" if clear else "refresh"
            print(f"devenv: Cannot {operation} SSH agent forwarding: {error}", file=sys.stderr)


def host_settings(docker="docker", *, checkout=None):
    from ssh_agent import MOUNT, SOCKET

    uid, gid = os.getuid(), os.getgid()
    args = {"DEV_UID": str(uid), "DEV_GID": str(gid)}
    env = {}
    volumes = []
    dev = {"build": {"args": args}, "environment": env, "volumes": volumes}
    relay = ssh_relay(checkout or Path.cwd())
    if relay is not None:
        volumes.append(bind(relay.sockets, str(MOUNT)))
        env["SSH_AUTH_SOCK"] = str(MOUNT / SOCKET)

    display = os.environ.get("DISPLAY", "")
    desktop = desktop_display(display)
    if desktop:
        cookie = x11_cookie(display)
        if cookie:
            credentials = desktop_directory(uid)
            credentials.mkdir(mode=0o700, exist_ok=True)
            private_directory(credentials, uid)
            atomic_write(credentials / "Xauthority", cookie)
            volumes.extend([bind(os.environ.get("DEVENV_X11_BIND_SOURCE", "/tmp/.X11-unix"), "/tmp/.X11-unix"),
                            bind(credentials, "/run/devenv-x11")])
            env.update(DISPLAY=f":{desktop[1]}{desktop[2] or ''}",
                       XAUTHORITY=str(DESKTOP_AUTHORITY))

    override = os.environ.get("DEVENV_DOCKER_SOCKET")
    if override is None:
        endpoint = os.environ.get("DOCKER_HOST")
        if os.environ.get("DOCKER_CONTEXT") or not endpoint:
            endpoint = subprocess.check_output(
                [docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True).strip()
        path = socket_path(endpoint.removeprefix("unix://")) if endpoint.startswith("unix://") else None
    else:
        path = socket_path(override)
        if override and not path:
            raise ValueError("DEVENV_DOCKER_SOCKET must point to a local Docker socket")
    if path:
        volumes.append(bind(path, "/var/run/docker.sock", read_only=False))
        dev["group_add"] = [str(path.stat().st_gid)]
        env["DEVENV_PROVISION_VM"] = "1"

    if KVM_DEVICE.is_char_device():
        dev["devices"] = ["/dev/kvm:/dev/kvm"]
        groups = dev.setdefault("group_add", [])
        gid = str(KVM_DEVICE.stat().st_gid)
        if gid not in groups:
            groups.append(gid)
    return dev


def prepare(local, docker="docker"):
    dev = host_settings(docker)
    args = dev["build"]["args"]
    override = {"services": {"base": {"build": {"args": args}}, "dev": dev}}
    atomic_write(local / "compose.json", (json.dumps(override, indent=2) + "\n").encode())


def start(compose, *, interactive=False):
    # The nested mount needs a directory in the host workspace.
    legacy = Path(".local/desktop")
    if legacy.is_symlink():
        raise ValueError("The existing X11 path cannot be a symlink")
    legacy.mkdir(exist_ok=True)
    image = subprocess.check_output([*compose, "config", "--images", "dev"], text=True).strip()
    inspect = subprocess.run(["docker", "image", "inspect", image],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if inspect.returncode:
        subprocess.run([*compose, "build", "dev"], check=True)
    options = ["--no-recreate"] if interactive else []
    subprocess.run([*compose, "up", "-d", "--no-build", "--pull", "never", *options, "dev"], check=True)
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


def uses_host_network(compose):
    model = subprocess.check_output([*compose, "config", "--no-env-resolution", "--format", "json", "dev"])
    return json.loads(model)["services"]["dev"].get("network_mode") == "host"


def ssh_cookie(remote):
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


def restore_cookie(source, authority):
    try:
        cookie = source.read_bytes()
    except FileNotFoundError:
        cookie = None
    except PermissionError:
        # The host and image may use different UIDs. Only the read needs root.
        result = subprocess.run(["sudo", "-n", "sh", "-c",
                                 'if [ -f "$1" ]; then cat -- "$1"; fi',
                                 "devenv-x11", str(source)], check=True, stdout=subprocess.PIPE)
        cookie = result.stdout
    if not cookie:
        authority.unlink(missing_ok=True)
        return
    atomic_write(authority, cookie)


def editor_desktop_authority():
    display = os.environ.get("DISPLAY", "")
    if os.environ.get("XAUTHORITY") == str(DESKTOP_AUTHORITY) and desktop_display(display):
        return SESSION_X11 / f"desktop-{display}"
    return None


def editor_shell(args):
    desktop = editor_desktop_authority()
    if desktop and not os.access(DESKTOP_AUTHORITY, os.R_OK):
        restore_cookie(DESKTOP_AUTHORITY, desktop)
        if desktop.is_file():
            os.environ["XAUTHORITY"] = str(desktop)
    shell = os.environ.get("DEVENV_EDITOR_SHELL") or os.environ["SHELL"]
    os.execv(shell, [shell, *args])


def session(action, compose, mux="tmux"):
    options = []
    display = os.environ.get("DISPLAY", "")
    remote = ssh_display(display)
    cookie = ssh_cookie(remote) if remote and uses_host_network(compose) else None
    if cookie:
        number = int(remote[1])
        authority = SESSION_X11 / f"Xauthority-{os.getuid()}-{number}"
        upload_cookie(compose, authority, cookie)
        options = ["-e", f"DISPLAY={display}", "-e", f"XAUTHORITY={authority}"]
    term = os.environ.get("DEVENV_TERM") or "xterm-256color"
    options.extend(["-e", f"TERM={term}"])
    if os.environ.get("COLORTERM"):
        options.extend(["-e", f"COLORTERM={os.environ['COLORTERM']}"])
    if action == "shell":
        command = ["sh", "-c", 'exec "$SHELL" -i']
    elif mux == "screen":
        command = ["screen", "-D", "-RR", "-S", "dev"]
    else:
        command = ["tmux", "new-session", "-A", "-s", "dev"]
    os.execvp(compose[0], [*compose, "exec", *options, "dev", *command])


def run(action, compose, *, session_start=False):
    if os.getuid() == 0:
        raise ValueError("Run as a regular development user")
    os.umask(0o077)
    if action in ("tmux", "mux", "shell") and compose:
        session(action, compose)
        return
    local = Path(".local")
    if local.is_symlink():
        raise ValueError(".local cannot be a symlink")
    local.mkdir(exist_ok=True)
    commands = {
        "build": ["build", "dev"],
        "rebuild": ["build", "--pull", "--no-cache", "dev"],
        "config": ["config", "--quiet"],
    }
    prepare_only = action == "prepare"
    if not prepare_only and (not compose or action not in ("up", "stop", "down", *commands)):
        raise ValueError("Invalid invocation for Compose preparation")
    # Keep the lock file in place so all invocations lock the same inode.
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(local / "compose.lock", flags, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if action in ("stop", "down"):
            subprocess.run([*compose, action], check=True)
            update_ssh_agent(Path.cwd(), clear=True)
        else:
            prepare(local, compose[0] if compose else "docker")
            if action == "up":
                start(compose, interactive=session_start)
                update_ssh_agent(Path.cwd())
            elif not prepare_only:
                subprocess.run([*compose, *commands[action]], check=True)


if __name__ == "__main__":
    try:
        if Path("/usr/local/libexec/devenv") in Path(sys.argv[0]).parents:
            editor_shell(sys.argv[1:])
        else:
            action = sys.argv[1] if len(sys.argv) > 1 else "prepare"
            compose = sys.argv[2:]
            session_start = action == "up" and compose[:1] == ["--no-recreate"]
            if session_start:
                compose = compose[1:]
            if Path(".copier-answers.yml").is_file() or Path("workspace.yaml").is_file():
                try:
                    from workspace_runtime import run as run_workspace
                except ModuleNotFoundError as error:
                    if error.name == "yaml":
                        raise ValueError("Host Python is missing PyYAML (package python3-yaml)") from None
                    raise
                run_workspace(action, compose, session_start=session_start)
            else:
                run(action, compose, session_start=session_start)
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode if error.returncode > 0 else 128 - error.returncode) from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"devenv: {error}") from None
