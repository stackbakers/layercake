#!/usr/bin/env python3
"""Prepare and apply machine-specific Compose settings."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile


EDITOR_COOKIE_STAGE = Path("/run/devenv-editor-cookies")
DESKTOP_AUTHORITY = Path("/run/devenv-x11/Xauthority")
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
    candidates = [directory / "Xauthority" for directory in (legacy, credentials)
                  if (directory / "Xauthority").is_file()]
    stage = editor_directory(uid)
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
        # Older templates also staged local desktop cookies for VS Code.
        if cookie.parent.resolve() not in mounted or (
            cookie.parent == stage and not ssh_display(cookie.name[len("editor-"):])
        ):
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


def prepare(local, compose=(), action="prepare"):
    uid, gid = os.getuid(), os.getgid()
    args = {"DEV_UID": str(uid), "DEV_GID": str(gid)}
    env = {}
    volumes = []
    dev = {"build": {"args": args}, "environment": env, "volumes": volumes}
    agent = socket_path(os.environ.get("SSH_AUTH_SOCK"))
    if agent:
        volumes.append(bind(agent, "/run/host-ssh-agent"))
        env["SSH_AUTH_SOCK"] = "/run/host-ssh-agent"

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
                       XAUTHORITY=str(DESKTOP_AUTHORITY))

    docker = os.environ.get("DEVENV_DOCKER_SOCKET", "")
    if docker:
        path = socket_path(docker)
        if path is None:
            raise ValueError("DEVENV_DOCKER_SOCKET muss auf einen lokalen Docker-Socket zeigen")
        volumes.append(bind(path, "/var/run/docker.sock", read_only=False))
        dev["group_add"] = [str(path.stat().st_gid)]
        env["DEVENV_PROVISION_VM"] = "1"

    override = {"services": {"base": {"build": {"args": args}}, "dev": dev}}
    pending_stage = local / "devenv-editor-stage"
    legacy_stage = local / "editor-stage"
    pending_source = legacy_source = None
    keep_pending_stage = False
    if compose:
        stage = editor_directory(uid)
        starting = action in ("up", "editor")
        before_compose = action == "prepare-before-compose"
        remote = ssh_display(display) if action == "editor" else None
        previous_stage = configured_editor_stage(local, stage)
        pending_source = read_editor_stage(pending_stage, stage, uid)
        legacy_source = read_editor_stage(legacy_stage, stage, uid)
        candidate = previous_stage or pending_source or legacy_source
        if starting and (stage.exists() or stage.is_symlink()):
            private_directory(stage, uid)
            if candidate is None and has_staged_ssh_cookies(stage):
                candidate = stage
        if remote or candidate:
            # Compose needs the generated override to read the network mode.
            if not previous_stage:
                write_override(local, override)
            host_network = uses_host_network(compose, defer_errors=before_compose)
            if host_network:
                if remote and update_editor_cookie(stage, display, remote):
                    volumes.append(bind(stage, str(EDITOR_COOKIE_STAGE)))
                elif candidate:
                    # The source may be visible only to the Docker host.
                    if candidate.exists() or candidate.is_symlink():
                        owner = int(candidate.name.rsplit("-", 2)[1])
                        private_directory(candidate, owner)
                    if not starting or has_running_editor_mount(compose, candidate):
                        volumes.append(bind(candidate, str(EDITOR_COOKIE_STAGE)))
            elif before_compose and candidate:
                # Later prerequisites can still replace a Compose input. Keep
                # the source available for the next check without mounting it.
                if not pending_source and os.path.lexists(pending_stage):
                    raise ValueError(f"Unerwarteter lokaler Pfad: {pending_stage}")
                atomic_write(pending_stage, os.fsencode(candidate))
                keep_pending_stage = True
    write_override(local, override)
    if pending_source and not keep_pending_stage:
        pending_stage.unlink(missing_ok=True)
    if legacy_source:
        legacy_stage.unlink(missing_ok=True)


def write_override(local, override):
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


def uses_host_network(compose, *, defer_errors=False):
    result = subprocess.run([*compose, "config", "--no-env-resolution", "--format", "json", "dev"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE if defer_errors else None)
    if defer_errors and result.returncode > 0:
        return None
    result.check_returncode()
    return json.loads(result.stdout)["services"]["dev"].get("network_mode") == "host"


def compose_inputs(command):
    """Emit literal local Compose inputs as GNU Make prerequisites."""
    try:
        options = iter(shlex.split(command))
    except ValueError:
        return
    override = Path.cwd() / ".local/compose.json"
    for option in options:
        if option == "--":
            break
        if option in ("-f", "--file"):
            name = next(options, "")
        elif option.startswith("--file="):
            name = option.removeprefix("--file=")
        elif option.startswith("-f"):
            name = option[2:].removeprefix("=")
        else:
            continue
        # Shell expansions, remote Compose sources and stdin are for Compose
        # to resolve. Never turn Make syntax from a path into a dependency.
        if name == "-" or not re.fullmatch(r"[\w./ @,+-]+", name):
            continue
        if Path(os.path.abspath(name)) != override:
            yield name.replace(" ", r"\ ")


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


def has_staged_ssh_cookies(directory):
    return any(not path.is_symlink() and path.is_file() and
               ssh_display(path.name[len("editor-"):]) for path in directory.glob("editor-*"))


def update_editor_cookie(directory, display, remote):
    path = directory / f"editor-{display}"
    cookie = ssh_cookie(remote)
    if cookie:
        directory.mkdir(mode=0o700, exist_ok=True)
        private_directory(directory, os.getuid())
        atomic_write(path, cookie)
        return True
    elif directory.exists() or directory.is_symlink():
        private_directory(directory, os.getuid())
        path.unlink(missing_ok=True)
    return False


def configured_editor_stage(local, stage):
    try:
        config = json.loads((local / "compose.json").read_bytes())
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    volumes = config.get("services", {}).get("dev", {}).get("volumes", [])
    for mount in volumes:
        if mount.get("target") == str(EDITOR_COOKIE_STAGE):
            source = editor_stage_source(mount["source"], stage)
            if source:
                return source
    return None


def read_editor_stage(path, stage, uid):
    try:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o600:
            return editor_stage_source(os.fsdecode(path.read_bytes()), stage)
    except FileNotFoundError:
        pass
    return None


def editor_stage_source(value, stage):
    source = Path(value)
    if source.parent == stage.parent and re.fullmatch(
        r"devenv-editor-x11-[0-9]+-[0-9a-f]{64}", source.name
    ):
        return source
    return None


def has_running_editor_mount(compose, stage):
    mounts = running_bind_mounts(compose)
    return any(mount.get("Destination") == str(EDITOR_COOKIE_STAGE) and
               mount["Source"] == str(stage) and mount.get("RW") is False
               for mount in mounts or ())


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
    os.umask(0o077)
    atomic_write(authority, cookie)


def editor_desktop_authority():
    display = os.environ.get("DISPLAY", "")
    if os.environ.get("XAUTHORITY") == str(DESKTOP_AUTHORITY) and desktop_display(display):
        return SESSION_X11 / f"desktop-{display}"
    return None


def restore_editor_cookie():
    display = os.environ.get("DEVENV_EDITOR_DISPLAY", "")
    if ssh_display(display):
        name = f"editor-{display}"
        restore_cookie(EDITOR_COOKIE_STAGE / name, SESSION_X11 / name)
    authority = editor_desktop_authority()
    if authority and not os.access(DESKTOP_AUTHORITY, os.R_OK):
        restore_cookie(DESKTOP_AUTHORITY, authority)


def editor_shell(args):
    display = os.environ.get("DEVENV_EDITOR_DISPLAY", "")
    desktop = editor_desktop_authority()
    if desktop and not os.access(DESKTOP_AUTHORITY, os.R_OK) and os.access(desktop, os.R_OK):
        os.environ["XAUTHORITY"] = str(desktop)
    if ssh_display(display):
        authority = SESSION_X11 / f"editor-{display}"
        if os.access(authority, os.R_OK):
            os.environ.update(DISPLAY=display, XAUTHORITY=str(authority))
    shell = os.environ.get("DEVENV_EDITOR_SHELL") or os.environ["SHELL"]
    os.execv(shell, [shell, *args])


def session(action, compose):
    options = []
    display = os.environ.get("DISPLAY", "")
    remote = ssh_display(display)
    cookie = ssh_cookie(remote) if remote and uses_host_network(compose) else None
    if cookie:
        number = int(remote[1])
        authority = SESSION_X11 / f"Xauthority-{os.getuid()}-{number}"
        upload_cookie(compose, authority, cookie)
        options = ["-e", f"DISPLAY={display}", "-e", f"XAUTHORITY={authority}"]
    command = (["tmux", "new-session", "-A", "-s", "dev"] if action == "tmux"
               else ["sh", "-c", 'exec "$SHELL" -i'])
    os.execvp(compose[0], [*compose, "exec", *options, "dev", *command])


def run(action, compose):
    if action == "compose-inputs" and len(compose) == 1:
        print(" ".join(compose_inputs(compose[0])))
        return
    if action == "editor-shell":
        editor_shell(compose)
        return
    if action == "editor-x11":
        restore_editor_cookie()
        return
    if os.getuid() == 0:
        raise ValueError("Bitte als normaler Entwicklungsbenutzer ausführen")
    os.umask(0o077)
    if action in ("tmux", "shell") and compose:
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
    prepare_only = action in ("prepare", "prepare-before-compose")
    if not prepare_only and (action not in ("up", "editor", *commands) or not compose):
        raise ValueError("Ungültiger Aufruf für die Compose-Vorbereitung")
    # Keep the lock file in place so all invocations lock the same inode.
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(local / "compose.lock", flags, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prepare(local, compose, action=action)
        if action in ("up", "editor"):
            start(compose)
            display = os.environ.get("DISPLAY", "")
            if action == "editor" and (ssh_display(display) or desktop_display(display)):
                subprocess.run([*compose, "exec", "-T", "-e", f"DEVENV_EDITOR_DISPLAY={display}",
                                "dev", "python3", "/workspace/.devenv/prepare.py", "editor-x11"],
                               check=True)
        elif not prepare_only:
            subprocess.run([*compose, *commands[action]], check=True)


if __name__ == "__main__":
    try:
        if Path("/usr/local/libexec/devenv") in Path(sys.argv[0]).parents:
            editor_shell(sys.argv[1:])
        else:
            action = sys.argv[1] if len(sys.argv) > 1 else "prepare"
            run(action, sys.argv[2:])
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode if error.returncode > 0 else 128 - error.returncode) from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"devenv: {error}") from None
