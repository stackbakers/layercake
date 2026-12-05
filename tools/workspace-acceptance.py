#!/usr/bin/env python3
"""Linux/Docker acceptance of generated workspace profiles through public commands."""

from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import secrets
import shlex
import select
import shutil
import struct
import subprocess
import sys
import tarfile
import termios
import tempfile
import time
import urllib.request

import yaml


ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "COMPOSE_ANSI": "never", "BUILDKIT_PROGRESS": "plain"}
for name in ("COMPOSE_PROJECT_NAME", "COMPOSE_PROFILES", "COMPOSE_FILE", "DISPLAY", "XAUTHORITY",
             "SSH_AUTH_SOCK", "SCOPE", "LAYER", "OUT", "PROFILE", "PROFILE_ROOTS", "PROFILE_SSH",
             "DEVENV_DOCKER_SOCKET", "DEVENV_SANDBOX"):
    ENV.pop(name, None)
ENV.update(GIT_AUTHOR_NAME="Workspace Acceptance", GIT_COMMITTER_NAME="Workspace Acceptance",
           GIT_AUTHOR_EMAIL="acceptance@example.invalid", GIT_COMMITTER_EMAIL="acceptance@example.invalid")
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def command(*args, cwd=ROOT, env=None, failure=False, timeout=900):
    result = subprocess.run(list(map(str, args)), cwd=cwd, env=ENV if env is None else env,
                            text=True, capture_output=True, timeout=timeout)
    if (result.returncode != 0) != failure:
        log = (result.stdout + result.stderr)[-12000:]
        raise RuntimeError(f"{cwd}: {args[:5]} (Status {result.returncode})\n{log}")
    return (result.stdout + result.stderr).strip()


def check(condition, description):
    if not condition:
        raise RuntimeError(description)


def wait(probe, description, timeout=20):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            result = probe()
            if result:
                return result
        except (OSError, RuntimeError):
            pass
        time.sleep(0.2)
    raise RuntimeError(description)


def note(message):
    print(message, flush=True)


def git(path, *args, **kwargs):
    return command("git", "-C", path, *args, **kwargs)


def commit(path, message):
    git(path, "add", "-A")
    git(path, "-c", "commit.gpgsign=false", "commit", "-qm", message)
    return git(path, "rev-parse", "HEAD")


def make(path, target, *assignments, **kwargs):
    return command("make", "--no-print-directory", target, *assignments, cwd=path, **kwargs)


def compose(path, *args, **kwargs):
    return command("docker", "compose", "--project-directory", ".", "-f", ".local/compose.json",
                   *args, cwd=path, **kwargs)


def dev(path, *args):
    return compose(path, "exec", "-T", "dev", *args)


def read_profile(path):
    return yaml.safe_load(path.read_text())


def manifest(path, **data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"version": 1, **data}, sort_keys=False))


def selected(app, profile, *, default=False):
    local = app / ".local"
    local.mkdir(exist_ok=True)
    pointer = local / "workspace-path"
    if default:
        pointer.unlink(missing_ok=True)
        (local / "workspace").symlink_to(profile, target_is_directory=True)
    else:
        (local / "workspace").unlink(missing_ok=True)
        pointer.write_text(str(profile) + "\n")


def app_clean(app, expected):
    check(git(app, "rev-parse", "HEAD") == expected, "The app HEAD changed")
    check(not git(app, "status", "--porcelain"), "The app working tree changed")


def require():
    names = ["docker", "git", "make", "ssh-agent", "ssh-add", "ssh-keygen", "xauth", "Xvfb", "xdpyinfo"]
    missing = [name for name in names if not shutil.which(name, path=ENV.get("PATH"))]
    if missing:
        raise RuntimeError("Missing required commands: " + ", ".join(missing))
    check(sys.platform.startswith("linux") and os.getuid() != 0, "Run on Linux as a non-root user")
    check(command("docker", "info", "--format", "{{.OSType}}") == "linux", "A Linux Docker daemon is required")
    command("docker", "compose", "version")
    command("docker", "buildx", "version")
    check(Path("/tmp/.X11-unix").is_dir(), "Missing local X11 socket directory /tmp/.X11-unix")


class Fixtures:
    def __init__(self, root, cleanup):
        self.root = root
        self.cleanup = cleanup
        self.template = root / "template checkout"
        self.ref = "v9.0.0"
        self.label = "layered-" + secrets.token_hex(4)
        self.image = self.label + "-sshd"
        cleanup.callback(self.remove_artifacts)
        shutil.copytree(ROOT, self.template, ignore=shutil.ignore_patterns(
            ".git", ".local", "__pycache__", "node_modules", ".venv", ".agent-delivery"))
        git(self.template, "init", "-q", "-b", "main")
        commit(self.template, "Workspace acceptance template")
        git(self.template, "tag", self.ref)

    def generate(self, name, *, profile=None, directory=None, env=None, roots=None, failure=False):
        output = (directory or self.root) / name
        # This is the Copier project name, shared by all ordinary clones.
        # The run prefix also scopes cleanup of every resulting image tag.
        args = [f"SOURCE={self.template}", f"REF={self.ref}",
                f"NAME={self.label}-{name}", f"OUT={output}"]
        if profile:
            args += [f"PROFILE={profile}"]
        if roots:
            args += [f"PROFILE_ROOTS={roots}"]
        log = make(ROOT, "generate", *args, env=env, failure=failure)
        if failure:
            check(not output.exists() or not any(output.iterdir()), "Failed workspace generation left output files")
            return log
        check(git(output, "rev-list", "--count", "HEAD") == "1", "Missing independent initial Git commit")
        return output

    def clone(self, source, name):
        replica = self.root / name
        git(self.root, "clone", "-q", str(source), str(replica))
        self.cleanup.callback(self.down, replica)
        return replica

    def remove_artifacts(self):
        tags = command("docker", "image", "ls", "--filter", f"reference={self.label}-*:*",
                       "--format", "{{.Repository}}:{{.Tag}}").splitlines()
        owned = [tag for tag in tags if tag.startswith(f"{self.label}-") and not tag.endswith(":<none>")]
        if owned:
            command("docker", "image", "rm", *owned)
        # Down only removes volumes named in the current profile's model.
        volumes = command("docker", "volume", "ls", "--filter", f"name={self.label}-",
                          "--format", "{{.Name}}").splitlines()
        owned = [volume for volume in volumes if volume.startswith(f"{self.label}-")]
        if owned:
            command("docker", "volume", "rm", *owned)

    @staticmethod
    def down(path):
        if (path / ".local/compose.json").is_file():
            try:
                make(path, "down")
            except RuntimeError as error:
                print(error, file=sys.stderr)
            try:
                compose(path, "down", "--volumes", "--remove-orphans")
            except RuntimeError as error:
                print(error, file=sys.stderr)


def make_marker(path, content, name):
    (path / "marker").write_text(content + "\n")
    (path / "Dockerfile").write_text(
        f"FROM base\nUSER root\nCOPY marker /usr/local/share/devenv/{name}\nUSER dev\n")


def dynamic_port(path, service):
    return int(compose(path, "port", service, "8080").splitlines()[0].rsplit(":", 1)[1])


def response(host, port):
    return HTTP.open(f"http://{host}:{port}", timeout=2).read().decode().strip()


def expect_service(host, port, marker):
    wait(lambda: response(host, port) == marker, f"Port {port} did not return {marker!r}")


def check_image(image, name, expected):
    args = ("docker", "run", "--rm", image, "cat", "/usr/local/share/devenv/" + name)
    check(command(*args) == expected, f"Image {image} contains an unexpected value for marker {name}")


def common_build(app, marker, expected, name):
    log = make(app, "build", "SCOPE=team")
    match = re.search(r"^Team image (\S+)", log, re.MULTILINE)
    check(match is not None, "Build output does not identify the team image")
    image = match[1]
    check_image(image, name, marker)
    check(image.rsplit(":", 1)[1] == expected, "Team image tag does not match the app HEAD")
    command("docker", "run", "--rm", image, "sh", "-ec",
            'test ! -e /usr/local/share/devenv/private-marker && '
            'test ! -e /usr/local/share/devenv/debug-marker && '
            'test ! -e /home/dev/.debug-marker')
    return image


def project_release(app, output, expected, marker=None):
    make(app, "release", f"OUT={output}")
    files = sorted(output.iterdir())
    check(len(files) == 3, "The release must contain an archive, provenance and checksums")
    archive = next(path for path in files if path.name.endswith(".tar.gz"))
    manifest_path = next(path for path in files if path.name.endswith(".manifest.json"))
    checksum = next(path for path in files if path.name.endswith(".sha256"))
    provenance = json.loads(manifest_path.read_text())
    check(provenance["app_commit"] == expected and provenance["archive"] == archive.name,
          "Release provenance does not match")
    for line in checksum.read_text().splitlines():
        digest, name = line.split("  ")
        check(digest == hashlib.sha256((output / name).read_bytes()).hexdigest(), f"Incorrect checksum for {name}")
    with tarfile.open(archive) as tree:
        members = tree.getnames()
        check(not any(".local" in Path(item).parts or "private" in Path(item).parts for item in members),
              "Release contains local profile data")
        lock = tree.extractfile("workspace.lock").read()
        private_markers = (b"PRIVATE-DOTFILE", b"ben-private", b"private-a", b"private-b",
                           b"UNCOMMITTED-TEAM-MARKER")
        for entry in tree:
            if entry.isfile():
                content = tree.extractfile(entry).read()
                check(not any(probe in content for probe in private_markers),
                      f"Release contains private or uncommitted data in {entry.name}")
        if marker is not None:
            check(tree.extractfile("marker").read().decode().strip() == marker,
                  "Release contents differ from the expected working tree")
    pinned = subprocess.check_output(["git", "-C", str(app), "show", f"{expected}:workspace.lock"], env=ENV)
    check(lock == pinned, "Archived lock differs from HEAD")
    return provenance


@contextmanager
def attached(app, keys):
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 120, 0, 0))
    env = {**ENV, **keys, "TERM": "xterm"}
    target, detach = env.pop("ACCEPTANCE_SESSION"), env.pop("ACCEPTANCE_DETACH")
    process = subprocess.Popen(["make", "--no-print-directory", target], cwd=app, env=env,
                               stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
    os.close(slave)
    output = b""

    def wait_output(marker, payload=None):
        nonlocal output
        end = time.monotonic() + 120
        next_input = time.monotonic() + 0.5
        while time.monotonic() < end:
            if payload and time.monotonic() >= next_input and process.poll() is None:
                os.write(master, payload)
                next_input = time.monotonic() + 1
            if select.select([master], [], [], 0.2)[0]:
                try:
                    new = os.read(master, 65536)
                except OSError:
                    break
                output += new
                if marker in output:
                    return
            if process.poll() is not None:
                break
        raise RuntimeError(f"Interactive {target} did not reach {marker!r}:\n"
                           + output[-2500:].decode(errors="replace"))

    try:
        wait_output(f".devenv/prepare.py {target} docker compose".encode())
        yield wait_output
        os.write(master, detach.encode())
        check(process.wait(timeout=20) == 0, f"{target} did not exit cleanly")
    finally:
        os.close(master)
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def sessions(app, mux, shell):
    if mux == "tmux":
        identity = ("tmux", "display-message", "-p", "#{session_created}:#{session_id}")
        detach = "\x02d"
    else:
        identity = ("sh", "-ec", "screen -ls | grep '[.]dev[[:space:]]' | awk '{print $1}'")
        detach = "\x01d"
    with attached(app, {"ACCEPTANCE_SESSION": "shell", "ACCEPTANCE_DETACH": "exit\n"}) as output:
        output(("ACCEPTANCE-SHELL=" + shell).encode(), b"printf 'ACCEPTANCE-SHELL=%s\\n' \"$0\"\n")
    previous = None
    for _ in range(2):
        with attached(app, {"ACCEPTANCE_SESSION": "mux", "ACCEPTANCE_DETACH": detach}) as output:
            output(b"ACCEPTANCE-ATTACH-ready", b"printf 'ACCEPTANCE-ATTACH-%s\\n' ready\n")
            current = dev(app, *identity)
            check(bool(current) and (previous is None or current == previous), f"Reattaching to {mux} switched sessions")
            previous = current


@contextmanager
def reconnect_agent(directory, name):
    agent, key = directory / f"{name}.sock", directory / name
    command("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key)
    process = subprocess.Popen(["ssh-agent", "-D", "-a", str(agent)], env=ENV,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait(agent.is_socket, f"Test SSH agent {name} is not listening")
        command("ssh-add", key, env={**ENV, "SSH_AUTH_SOCK": str(agent)})
        public = key.with_suffix(".pub")
        yield str(agent), command("ssh-keygen", "-lf", public).split()[1], public.read_text().strip()
    finally:
        process.terminate()
        process.wait(timeout=10)


def tmux_agent_reconnect(app):
    def identity():
        container = compose(app, "ps", "-q", "dev")
        started = command("docker", "inspect", "--format", "{{.State.StartedAt}}", container)
        tmux = dev(app, "tmux", "display-message", "-t", "dev", "-p", "#{session_id}:#{pane_id}:#{pane_pid}")
        shell, endpoint = dev(app, "cat", "/tmp/acceptance-agent-pane").splitlines()
        check(container and started and re.fullmatch(r"\$\d+:%\d+:\d+", tmux), "Missing tmux or container identity")
        check(shell == tmux.rsplit(":", 1)[-1], "The SSH signing check did not run in the tmux pane shell")
        check(endpoint == "/run/devenv-ssh-agent/agent.sock", "The pane did not inherit the stable socket")
        return container, started, tmux, shell, endpoint

    def verify(output, label, fingerprint, public, old=None):
        key = f"/tmp/acceptance-agent-{label}.pub"
        dev(app, "sh", "-ec", 'printf "%s\\n" "$1" > "$2"', "sh", public, key)
        actions = ["listed=$(ssh-add -l)", f"printf '%s\\n' \"$listed\" | grep -Fq -- {shlex.quote(fingerprint)}"]
        if old is not None:
            actions.append(f"! printf '%s\\n' \"$listed\" | grep -Fq -- {shlex.quote(old)}")
        actions.extend([f"ssh-add -T {key}",
                        'printf "%s\\n%s\\n" "$$" "$SSH_AUTH_SOCK" > /tmp/acceptance-agent-pane',
                        f"printf 'ACCEPTANCE-SIGNED-%s\\n' {label}"])
        output(f"ACCEPTANCE-SIGNED-{label}".encode(), (" && ".join(actions) + "\n").encode())
        return identity()

    keys = {"ACCEPTANCE_SESSION": "mux", "ACCEPTANCE_DETACH": "\x02d"}
    # The relay runs in the runner's namespace. The test agents need no daemon mount.
    with tempfile.TemporaryDirectory(prefix="wa-keys-", dir="/tmp") as temporary:
        directory = Path(temporary)
        with reconnect_agent(directory, "A") as (socket_a, fingerprint_a, public_a):
            with attached(app, {**keys, "SSH_AUTH_SOCK": socket_a}) as output:
                before = verify(output, "A", fingerprint_a, public_a)
        with reconnect_agent(directory, "B") as (socket_b, fingerprint_b, public_b):
            check(socket_a != socket_b and fingerprint_a != fingerprint_b, "The reconnect fixtures share an agent")
            with attached(app, {**keys, "SSH_AUTH_SOCK": socket_b}) as output:
                check(verify(output, "B", fingerprint_b, public_b, old=fingerprint_a) == before,
                      "The reconnect changed the container, tmux session, pane, shell or agent environment")
            with attached(app, keys) as output:
                check(verify(output, "retained", fingerprint_b, public_b, old=fingerprint_a) == before,
                      "Agentless reattachment changed the selected agent or workspace")
    note("Verified tmux reconnect and signing in the original pane with a replacement SSH agent")


@contextmanager
def ssh_fixture(fixture):
    directory = fixture.root / "ssh fixture"
    directory.mkdir(mode=0o700)
    home = fixture.root / "ssh-home"
    (home / ".ssh").mkdir(parents=True, mode=0o700)
    for key in ("host", "client"):
        command("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", directory / key)
    remote = directory / "ssh-profile"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    make_marker(remote, "ssh-parent", "ssh-marker")
    manifest(remote / "workspace.yaml", contributes={"dockerfile": "Dockerfile"})
    manifest(remote / "workspace.lock", layers={})
    commit(remote, "SSH parent profile")
    (directory / "sshd.cfg").write_text(
        "Port 2222\nHostKey /fixture/host\nAuthorizedKeysFile /fixture/client.pub\n"
        "PasswordAuthentication no\nKbdInteractiveAuthentication no\nAllowUsers fixture\n"
        "PidFile /run/sshd/fixture.pid\n")
    image_context = fixture.root / "sshd image"
    image_context.mkdir()
    (image_context / "Dockerfile").write_text(
        "FROM python:3.12-slim-bookworm\n"
        "ARG FIXTURE_UID\n"
        "RUN apt-get update && apt-get install -y --no-install-recommends git openssh-server "
        '&& useradd -u "$FIXTURE_UID" -m fixture && passwd -d fixture '
        "&& mkdir -p /run/sshd && rm -rf /var/lib/apt/lists/*\n")
    command("docker", "build", "-t", fixture.image, "--build-arg",
            f"FIXTURE_UID={os.getuid()}", image_context)
    container = command("docker", "run", "-d",
                        "--mount", f"type=bind,source={directory},target=/fixture,readonly",
                        fixture.image, "/usr/sbin/sshd", "-D", "-e", "-f", "/fixture/sshd.cfg")
    try:
        address = command("docker", "inspect", "-f", "{{.NetworkSettings.Networks.bridge.IPAddress}}", container)
        port = 2222
        public = " ".join((directory / "host.pub").read_text().split()[:2])
        known = home / ".ssh/known_hosts"
        known.write_text(f"[{address}]:{port} {public}\n")
        agent = fixture.root / "agent.sock"
        process = subprocess.Popen(["ssh-agent", "-D", "-a", str(agent)], env=ENV,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            wait(agent.is_socket, "Test SSH agent is not listening")
            ssh = shlex.join(["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                              "-o", f'UserKnownHostsFile="{known}"'])
            env = {**ENV, "SSH_AUTH_SOCK": str(agent), "HOME": str(home), "PROFILE_SSH": "1",
                   "GIT_SSH_COMMAND": ssh}
            command("ssh-add", directory / "client", env=env)
            url = f"ssh://fixture@{address}:{port}/fixture/ssh-profile"
            try:
                wait(lambda: command("git", "ls-remote", url, "HEAD", env=env), "SSH profile source is missing")
            except RuntimeError:
                print(command("docker", "logs", container), file=sys.stderr)
                command("git", "ls-remote", url, "HEAD", env=env)
                raise
            yield url, env, command("ssh-keygen", "-lf", directory / "client.pub").split()[1]
        finally:
            process.terminate()
            process.wait(timeout=10)
    finally:
        command("docker", "rm", "--force", container)


@contextmanager
def x11(root, env):
    authority = root / "Xauthority"
    authority.touch(mode=0o600)
    runtime = root / "x11 runtime"
    runtime.mkdir(mode=0o700)
    displays = [number for number in range(121, 199)
                if not Path(f"/tmp/.X11-unix/X{number}").exists()
                and not Path(f"/tmp/.X{number}-lock").exists()]
    check(bool(displays), "No free Xvfb display for the test")
    display = f":{secrets.choice(displays)}"
    command("xauth", "-f", authority, "add", display, "MIT-MAGIC-COOKIE-1", secrets.token_hex(16))
    process = subprocess.Popen(["Xvfb", display, "-screen", "0", "800x600x24", "-nolisten", "tcp",
                                "-auth", str(authority)], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        settings = {**env, "DISPLAY": display, "XAUTHORITY": str(authority), "XDG_RUNTIME_DIR": str(runtime)}
        wait(lambda: "dimensions:" in command("xdpyinfo", env=settings), "Cannot reach Xvfb with the test cookie")
        yield settings
    finally:
        process.terminate()
        process.wait(timeout=10)


def ssh_generation(fixture, url, env):
    addon = fixture.root / "extra local source"
    addon.mkdir()
    git(addon, "init", "-q", "-b", "main")
    (addon / "probe").write_text("additional local source\n")
    commit(addon, "Separate local source")
    seed = fixture.root / "local profile checkout"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    manifest(seed / "workspace.yaml", parent={"source": url, "branch": "main"}, layers=[
        {"id": "extra", "source": f"../{addon.name}", "branch": "main",
         "contributes": {}},
    ])
    app = fixture.generate("separate-sources")
    # This separate profile does not descend from the new app. Build its own
    # first lock using a generated Makefile as an ordinary Git project.
    for filename in ("Makefile", ".copier-answers.yml"):
        shutil.copy2(app / filename, seed / filename)
    shutil.copytree(app / ".devenv", seed / ".devenv", ignore=shutil.ignore_patterns("__pycache__"))
    make(seed, "update", env=env)
    commit(seed, "Independent local profile with SSH parent")
    fixture.generate("missing-profile-root", profile=seed, env=env, failure=True)
    derived = fixture.generate("ssh-derived", profile=seed, env=env, roots=addon)
    pin = read_profile(derived / "workspace.lock")["parent"]
    check(pin["source"] == str(seed) and pin["commit"] == git(seed, "rev-parse", "HEAD"),
          "Generator did not save a persistent parent address")
    make(derived, "config", env=env)
    # Re-resolve and build after the generating toolchain has exited.
    log = make(derived, "build", "SCOPE=team", env=env)
    image = re.search(r"^Team image (\S+)", log, re.MULTILINE)[1]
    check_image(image, "ssh-marker", "ssh-parent")
    note("Verified a separate template, local profile, additional source and SSH parent")


def team_service():
    return {"image": "python:3.12-slim-bookworm", "command": ["python", "-m", "http.server", "8080", "--directory", "/srv"],
            "ports": ["8080"], "volumes": ["${DEVENV_ACCEPTANCE_DATA_DIR:-./service}:/srv:ro"]}


def profile_family(fixture):
    organization = fixture.generate("organization")
    make_marker(organization, "org", "org-marker")
    (organization / "mount").mkdir()
    (organization / "mount/marker").write_text("organization-mount\n")
    org_manifest = read_profile(organization / "workspace.yaml")
    org_manifest["contributes"]["mounts"] = {
        "/organization": "./mount",
        "/organization-editable": {"source": "./mount", "read_only": False},
    }
    (organization / "workspace.yaml").write_text(yaml.safe_dump(org_manifest))
    commit(organization, "Organizational build and mount")
    app = fixture.generate("team-app", profile=organization)
    make_marker(app, "team-head", "team-marker")
    with (app / "Dockerfile").open("a") as dockerfile:
        dockerfile.write("COPY marker /home/dev/.team-proof\nUSER root\nRUN apt-get update && apt-get install -y --no-install-recommends "
                         "x11-utils && rm -rf /var/lib/apt/lists/*\nUSER dev\n")
    (app / "service").mkdir()
    (app / "service/index.html").write_text("team-service")
    context = app / "aux-context"
    context.mkdir()
    image_entrypoint = ["/bin/sh", "-ec", "printf '%s\\n' image-entrypoint \"$0\" > /worker-mode; exec sleep infinity"]
    auxiliary_dockerfile = (
        "FROM alpine:3.22\nCOPY marker /built-from\n"
        "ARG INCLUDE_SCOPE\nRUN printf '%s\\n' \"$INCLUDE_SCOPE\" > /build-scoped\n"
        f"ENTRYPOINT {json.dumps(image_entrypoint)}\n"
        'CMD ["image-command"]\n'
    )
    (context / "Dockerfile").write_text(auxiliary_dockerfile)
    (context / "marker").write_text("aux-fallback\n")
    nested = app / "auxiliary/nested"
    nested.mkdir(parents=True)
    (nested / "scope.env").write_text(
        "DEVENV_ACCEPTANCE_INCLUDE_ONLY='include $TOKEN \"quoted\"'\n"
        "DEVENV_ACCEPTANCE_INCLUDE_OVERRIDE=include-override\n"
        "DEVENV_ACCEPTANCE_INCLUDE_SHELL=/bin/sh\n")
    (nested / "compose.yaml").write_text(yaml.safe_dump({"volumes": {"selected-state": {}}, "services": {"aux": {
        "build": {"context": "${DEVENV_ACCEPTANCE_AUX_CONTEXT:-../../aux-context}",
                  "args": {"INCLUDE_SCOPE": "${DEVENV_ACCEPTANCE_INCLUDE_ONLY:-wrong}"}},
        "entrypoint": ["${DEVENV_ACCEPTANCE_INCLUDE_SHELL:-/invalid-shell}", "-ec",
                       "printf '%s\\n' \"$$0\" > /command-scoped; exec sleep infinity"],
        "command": ["${DEVENV_ACCEPTANCE_INCLUDE_ONLY:-wrong}"],
        "environment": {
            "INCLUDE_SCOPE": "${DEVENV_ACCEPTANCE_INCLUDE_ONLY:-wrong}",
            "INCLUDE_OVERRIDE": "${DEVENV_ACCEPTANCE_INCLUDE_OVERRIDE:-wrong}",
        },
        "volumes": ["${DEVENV_ACCEPTANCE_DATA_DIR:-../../service}:/live:ro"],
    }}}))
    (nested.parent / "selection.env").write_text("DEVENV_ACCEPTANCE_NESTED_COMPOSE=./nested/compose.yaml\n")
    (nested.parent / "compose.yaml").write_text(yaml.safe_dump({"include": [{
        "path": "${DEVENV_ACCEPTANCE_NESTED_COMPOSE:?missing fixture file}", "env_file": "./nested/scope.env",
    }]}))
    (app / "compose.yaml").write_text(yaml.safe_dump({
        "include": [{"path": "${DEVENV_ACCEPTANCE_OUTER_COMPOSE:-./auxiliary/compose.yaml}",
                     "env_file": "./auxiliary/selection.env"}],
        "services": {"team-http": team_service(), "reset-http": team_service(),
                     "worker": {
                         "build": {"context": "./aux-context"}, "command": ["team-command"],
                         "entrypoint": ["/bin/sh", "-ec", "printf '%s\\n' team-entrypoint \"$$0\" > /worker-mode; "
                                        "exec sleep infinity"],
                     },
                     "dev": {"volumes": ["${PWD}:/app-bind:ro"], "environment": {
                         "ACCEPTANCE_LITERAL": "${DEVENV_ACCEPTANCE_LITERAL:-$$DEFAULT}"}}},
    }))
    app_commit = commit(app, "Team toolchain and HTTP service")
    developer = fixture.generate("anna", profile=app, roots=organization)
    for path, marker in ((developer / "dotfiles", "WRONG-REPOSITORY-ROOT"),
                         (developer / "debug/dotfiles", "PRIVATE-DOTFILE-DEBUG")):
        path.mkdir(parents=True)
        (path / "marker").write_text(marker + "\n")
    laptop = developer / "laptop"
    laptop.mkdir()
    make_marker(laptop, "laptop", "laptop-marker")
    with (laptop / "Dockerfile").open("a") as dockerfile:
        dockerfile.write("ARG DEV_UID\nARG DEV_GID\nCOPY --chown=${DEV_UID}:${DEV_GID} marker /home/dev/.topology\n")
    (laptop / "mount").mkdir()
    (laptop / "mount/marker").write_text("laptop-mount\n")
    (laptop / "compose.yaml").write_text(yaml.safe_dump({
        "include": ["${DEVENV_ACCEPTANCE_STARTUP_FILE:-./startup.yaml}"],
        "services": {"aux": {"volumes": ["selected-state:/profile-state"]}},
    }))
    (laptop / "startup.yaml").write_text(yaml.safe_dump({"services": {
        "worker": {"command": None, "entrypoint": None},
    }}))
    parent = {"source": "..", "branch": "main"}
    manifest(laptop / "workspace.yaml", parent=parent,
             contributes={"dockerfile": "Dockerfile", "compose": "compose.yaml", "mounts": {"/laptop": "./mount"}})
    debug = developer / "debug"
    make_marker(debug, "debug", "debug-marker")
    with (debug / "Dockerfile").open("a") as dockerfile:
        dockerfile.write("COPY dotfiles/marker /home/dev/.debug-marker\nUSER root\nRUN apt-get update && apt-get install -y --no-install-recommends "
                         "zsh screen && rm -rf /var/lib/apt/lists/*\nUSER dev\n")
    (debug / "mount").mkdir()
    (debug / "mount/marker").write_text("debug-mount\n")
    debug_compose = yaml.safe_dump({
        "services": {"debug-http": {"image": "python:3.12-slim-bookworm", "ports": ["8080"],
                                   "command": ["python", "-m", "http.server", "8080", "--directory", "/data"],
                                   "volumes": ["debug-data:/data", "./mount:/debug-editable"]},
                     "reset-http": {"ports": []}},
        "volumes": {"debug-data": {}},
    })
    (debug / "compose.yaml").write_text(debug_compose.replace("    ports: []", "    ports: !reset []"))
    manifest(debug / "workspace.yaml", parent=parent, shell="/bin/zsh", multiplexer="screen",
             contributes={"dockerfile": "Dockerfile", "compose": "compose.yaml",
                          "mounts": {"/debug": "./mount"}})
    for profile in (laptop, debug):
        selected(app, profile)
        make(app, "update", "SCOPE=local")
    (app / ".local/workspace-path").unlink()
    nested_commit = commit(developer, "Laptop and Debug at the same Git revision")
    roots = f"{app}\n{organization}"
    customer = fixture.generate("customer-a", profile=f"{developer}#debug/workspace.yaml", roots=roots)
    laptop_child = fixture.generate("laptop-child", profile=f"{developer}#laptop/workspace.yaml", roots=roots)
    pins = [read_profile(profile / "workspace.lock")["parent"] for profile in (customer, laptop_child)]
    check(pins[0]["commit"] == pins[1]["commit"] == nested_commit and pins[0]["manifest"] != pins[1]["manifest"],
          "Two profiles at the same commit were treated as identical")
    return organization, app, app_commit, developer, laptop, debug, customer


def private_updates(fixture, app, anna, developer, laptop, debug, customer):
    old = (customer / "workspace.lock").read_bytes()
    old_laptop = (laptop / "workspace.lock").read_bytes()
    old_team = (app / "workspace.lock").read_bytes()
    layer = fixture.root / "private layer source"
    layer.mkdir()
    git(layer, "init", "-q", "-b", "main")
    make_marker(layer, "private-a", "private-marker")
    manifest(layer / "layer.yaml", contributes={"dockerfile": "Dockerfile"})
    first = commit(layer, "Private A")
    doc = read_profile(debug / "workspace.yaml")
    doc["layers"] = [{"id": "private-tools", "source": str(layer), "branch": "main"}]
    (debug / "workspace.yaml").write_text(yaml.safe_dump(doc))
    selected(anna, debug)
    make(anna, "update", "SCOPE=local")
    debug_commit = commit(developer, "Debug enables independently pinned layer")
    check((customer / "workspace.lock").read_bytes() == old, "Update changed the child lock")
    selected(anna, customer)
    make(anna, "up")
    check(dev(anna, "sh", "-ec", "test ! -f /usr/local/share/devenv/private-marker && echo pinned") == "pinned",
          "Customer A adopted Debug before updating")
    make(customer, "update")
    check(read_profile(customer / "workspace.lock")["parent"]["commit"] == debug_commit,
          "Customer A did not adopt Debug after updating")
    make_marker(layer, "private-b", "private-marker")
    second = commit(layer, "Private B")
    selected(anna, debug)
    make(anna, "update", "SCOPE=local", "LAYER=private-tools")
    check(read_profile(debug / "workspace.lock")["layers"]["private-tools"]["commit"] == second,
          "Targeted private update did not advance the layer")
    private_commit = commit(developer, "Update private toolchain lock")
    second_profile = fixture.clone(developer, "anna-private-second")
    second_app = fixture.clone(app, "app-anna-second")
    selected(second_app, second_profile / "debug")
    check(read_profile(second_profile / "debug/workspace.lock")["layers"]["private-tools"]["commit"] == second,
          "Second private checkout has a different revision")
    make(second_app, "build")
    second_image = read_profile(second_app / ".local/compose.json")["services"]["dev"]["image"]
    check_image(second_image, "private-marker", "private-b")
    check(git(second_profile, "rev-parse", "HEAD") == private_commit, "Incorrect private Git revision")
    selected(anna, customer)
    make(anna, "up")
    check(dev(anna, "cat", "/usr/local/share/devenv/private-marker") == "private-a",
          "Targeted Debug update changed Customer A prematurely")
    check(read_profile(customer / "workspace.lock")["parent"]["commit"] == debug_commit,
          "Customer A lock changed without an update")
    check(read_profile(second_profile / "debug/workspace.lock")["layers"]["private-tools"]["commit"] != first,
          "Private fixture commits must differ")
    check((app / "workspace.lock").read_bytes() == old_team and (laptop / "workspace.lock").read_bytes() == old_laptop,
          "Update changed unrelated locks")
    note("Verified deferred parent updates, a targeted private update and a second profile checkout")
    return layer


def lifecycle(fixture, host, agent_env, fingerprint):
    organization, app, revision, developer, laptop, debug, customer = profile_family(fixture)
    anna = fixture.clone(app, "app-anna")
    ben = fixture.clone(app, "app-ben")
    ben_profile = fixture.generate("ben", profile=app, roots=organization)
    make_marker(ben_profile, "ben-private", "private-marker")
    commit(ben_profile, "Ben's own workspace tools")
    ben_lock = (ben_profile / "workspace.lock").read_bytes()
    ci = fixture.clone(app, "app-ci")
    branches = {path: git(path, "branch", "--show-current") for path in (anna, ben, ci)}
    selected(anna, laptop, default=True)
    (ben / ".local").mkdir()
    (ben / ".local/workspace-path").write_text("relative/path\n")
    check("absolute path" in make(ben, "up", failure=True), "Invalid profile pointer was accepted")
    (ben / ".local/workspace-path").unlink()
    selected(ben, ben_profile)
    alternate = anna / ".local" / 'data $with "quotes"'
    alternate.mkdir()
    (alternate / "index.html").write_text("anna-dynamic-service")
    auxiliary_context = anna / ".local" / 'aux $build "context"'
    auxiliary_context.mkdir()
    shutil.copyfile(app / "aux-context/Dockerfile", auxiliary_context / "Dockerfile")
    (auxiliary_context / "marker").write_text("aux-absolute\n")
    literal = 'literal $TOKEN with "quotes"'
    (anna / ".env").write_text(
        f"DEVENV_ACCEPTANCE_DATA_DIR='{alternate}'\n"
        f"DEVENV_ACCEPTANCE_AUX_CONTEXT='{auxiliary_context}'\n"
        f"DEVENV_ACCEPTANCE_LITERAL='{literal}'\n"
        "DEVENV_ACCEPTANCE_INCLUDE_OVERRIDE=app-override\n"
        "DEVENV_ACCEPTANCE_OUTER_COMPOSE=./auxiliary/compose.yaml\n")
    make(anna, "config")
    make(anna, "up")
    check(dev(anna, "cat", "/app-bind/marker") == "team-head", "Missing dynamic PWD bind mount")
    check(dev(anna, "printenv", "ACCEPTANCE_LITERAL") == literal, "Compose interpolated the value twice")
    make(ben, "up")
    dev(ben, "sh", "-ec", 'test -z "${DISPLAY:-}"; '
        'test "$SSH_AUTH_SOCK" = /run/devenv-ssh-agent/agent.sock; '
        'status=0; ssh-add -l || status=$?; test "$status" -eq 2')
    check(compose(anna, "exec", "-T", "aux", "cat", "/built-from", "/live/index.html") ==
          "aux-absolute\nanna-dynamic-service", "Additional service is missing its absolute build context or bind mount")
    check(compose(ben, "exec", "-T", "aux", "cat", "/built-from", "/live/index.html") ==
          "aux-fallback\nteam-service", "Additional service is missing its relative build context or bind mount")
    for path, expected in ((anna, "image-entrypoint\nimage-command"), (ben, "team-entrypoint\nteam-command")):
        wait(lambda: compose(path, "exec", "-T", "worker", "cat", "/worker-mode") == expected,
             f"Worker in {path.name} has an incorrect startup command or entrypoint")
    check(compose(anna, "exec", "-T", "aux", "sh", "-ec",
                  "grep -q ' /profile-state ' /proc/self/mountinfo; echo layer-volume > /profile-state/proof; "
                  "cat /profile-state/proof") == "layer-volume", "Private profile is missing the volume declaration from the team include")
    compose(ben, "exec", "-T", "aux", "test", "!", "-d", "/profile-state")
    scoped = 'include $TOKEN "quoted"'
    for path, override in ((anna, "app-override"), (ben, "include-override")):
        variables = compose(path, "exec", "-T", "aux", "printenv", "INCLUDE_SCOPE", "INCLUDE_OVERRIDE")
        check(variables == f"{scoped}\n{override}", "Include and app interpolation environments were mixed")
        values = compose(path, "exec", "-T", "aux", "cat", "/build-scoped", "/command-scoped")
        check(values == f"{scoped}\n{scoped}", "Build argument or startup command lost the include environment")
        config = path / ".local/compose.json"
        check(config.stat().st_mode & 0o777 == 0o600, "Generated Compose configuration is not private")
        check(git(path, "check-ignore", ".local/compose.json") == ".local/compose.json",
              "Git does not ignore the generated Compose configuration")
        check(".local" in (path / ".dockerignore").read_text().splitlines(),
              "Build context includes the local Compose configuration")
    models = [read_profile(path / ".local/compose.json") for path in (anna, ben)]
    check(models[0]["name"] != models[1]["name"], "Checkouts share a Compose project name")
    ben_id = compose(ben, "ps", "-q", "dev")
    ben_started = command("docker", "inspect", "--format", "{{.State.StartedAt}}", ben_id)
    for path, home in ((anna, "anna-home"), (ben, "ben-home")):
        check(dev(path, "cat", "/organization/marker") == "organization-mount", "Missing organization mount")
        check(dev(path, "cat", "/usr/local/share/devenv/org-marker") == "org", "Missing organization build marker")
        check(dev(path, "cat", "/usr/local/share/devenv/team-marker") == "team-head", "Missing team toolchain")
        dev(path, "sh", "-ec", f"echo {home} > ~/.acceptance-home")
    dev(anna, "sh", "-ec", "echo local-edit > /organization-editable/marker")
    check(dev(anna, "cat", "/organization/marker") == "organization-mount",
          "Writable mount changed the pinned organization revision")
    check(dev(ben, "cat", "/organization-editable/marker") == "organization-mount",
          "Writable mount was shared across checkouts")
    check(dev(anna, "cat", "/laptop/marker") == "laptop-mount", "Missing laptop mount")
    check(dev(anna, "cat", "/usr/local/share/devenv/laptop-marker") == "laptop", "Missing laptop toolchain")
    check(dev(anna, "cat", "/home/dev/.topology") == "laptop", "Missing file before switching profiles")
    ports = [dynamic_port(path, "team-http") for path in (anna, ben)]
    check(ports[0] != ports[1], "Dynamic host ports are shared across checkouts")
    expect_service(host, ports[0], "anna-dynamic-service")
    expect_service(host, ports[1], "team-service")
    reset_ports = [dynamic_port(path, "reset-http") for path in (anna, ben)]
    expect_service(host, reset_ports[0], "anna-dynamic-service")
    expect_service(host, reset_ports[1], "team-service")
    note("Started organization mounts and two concurrently published team services")
    tmux_agent_reconnect(anna)
    sessions(anna, "tmux", "/bin/bash")
    note("Verified organization and team services, parallel checkouts, separate homes and Bash/tmux")

    selected(anna, customer)
    make(anna, "editor")
    reset_service = compose(anna, "ps", "-q", "reset-http")
    check(reset_service and not command("docker", "port", reset_service),
          "Compose reset left a host port published")
    try:
        response(host, reset_ports[0])
    except OSError:
        pass
    else:
        raise RuntimeError("A host port removed by Compose reset is still reachable")
    expect_service(host, reset_ports[1], "team-service")
    check(dev(anna, "cat", "/debug/marker") == "debug-mount", "Missing debug mount")
    check(dev(anna, "cat", "/usr/local/share/devenv/debug-marker") == "debug", "Missing debug toolchain")
    debug_service = read_profile(anna / ".local/compose.json")["services"]["dev"]
    debug_image = debug_service["image"]
    check(command("docker", "run", "--rm", debug_image, "cat", "/home/dev/.debug-marker") ==
          "PRIVATE-DOTFILE-DEBUG", "The debug dotfile in the image came from the wrong manifest directory")
    dev(anna, "sh", "-ec", "test ! -e ~/.debug-marker && test ! -e ~/.devenv-dotfiles.json && "
        "test ! -e ~/.devenv-dotfiles.lock && echo edited > ~/.topology")
    check(dev(anna, "/usr/local/libexec/devenv/editor-shell", "-c", "echo $ZSH_VERSION"),
          "The editor is using the wrong shell")
    dev(anna, "sh", "-ec", "test ! -e /laptop && test ! -e /usr/local/share/devenv/laptop-marker")
    sessions(anna, "screen", "/bin/zsh")
    with x11(fixture.root, agent_env) as env:
        make(anna, "up", env=env)
        check(fingerprint in dev(anna, "ssh-add", "-l"), "SSH test key is missing from the container agent")
        check("dimensions:" in dev(anna, "xdpyinfo"), "Cannot reach Xvfb using Xauthority in the container")
    make(anna, "up")
    dev(anna, "sh", "-ec", 'test -z "${DISPLAY:-}"')
    check(fingerprint in dev(anna, "ssh-add", "-l"), "Agentless startup discarded the active agent")
    dev(anna, "sh", "-ec", 'test -f .agents/skills/template-update/SKILL.md && '
        'python3 .agents/skills/template-update/scripts/check-update.py --help >/dev/null && '
        'test -f .agents/skills/provision-vm/SKILL.md && '
        'python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu --dry-run >/dev/null')
    compose(anna, "exec", "-T", "--user", "root", "debug-http",
            "sh", "-ec", "echo debug-persistent > /data/index.html; echo local-debug > /debug-editable/marker")
    check(dev(anna, "cat", "/debug/marker") == "debug-mount",
          "Writable Compose mount changed the pinned debug revision")
    debug_port = dynamic_port(anna, "debug-http")
    expect_service(host, debug_port, "debug-persistent")
    selected(anna, laptop)
    make(anna, "up")
    check(compose(anna, "exec", "-T", "aux", "cat", "/profile-state/proof") == "layer-volume",
          "Private profile lost its volume when switching profiles")
    old_service = command("docker", "ps", "-aq", "--filter",
                          f"label=com.docker.compose.project={models[0]['name']}",
                          "--filter", "label=com.docker.compose.service=debug-http")
    check(not old_service, "Deselected service container was not removed")
    try:
        response(host, debug_port)
    except OSError:
        pass
    else:
        raise RuntimeError("Deselected debug service did not release its port")
    check(dev(anna, "cat", "/home/dev/.topology") == "edited", "Switching profiles overwrote the home directory")
    selected(anna, customer)
    make(anna, "up")
    expect_service(host, dynamic_port(anna, "debug-http"), "debug-persistent")
    check(compose(ben, "ps", "-q", "dev") == ben_id and command(
        "docker", "inspect", "--format", "{{.State.StartedAt}}", ben_id) == ben_started,
        "Switching profiles changed Ben's container")
    expect_service(host, ports[1], "team-service")
    note("Verified Zsh/Screen, editor access, SSH/X11, headless operation, dotfiles and service switching")
    layer = private_updates(fixture, app, anna, developer, laptop, debug, customer)
    check((ben_profile / "workspace.lock").read_bytes() == ben_lock and
          dev(ben, "cat", "/usr/local/share/devenv/private-marker") == "ben-private",
          "Anna's update changed Ben's private revision")
    lock = (customer / "workspace.lock").read_bytes()
    make(anna, "rebuild")
    check((customer / "workspace.lock").read_bytes() == lock, "Rebuilding changed pinned revisions")
    make(anna, "up")
    check(dev(anna, "cat", "/home/dev/.acceptance-home") == "anna-home" and
          dev(ben, "cat", "/home/dev/.acceptance-home") == "ben-home", "Home directory did not survive a build or profile switch")
    for path in (anna, ben, ci):
        app_clean(path, revision)
        check(git(path, "branch", "--show-current") == branches[path], "Switching profiles changed the app branch")

    moved = fixture.root / "offline private repository"
    developer.rename(moved)
    layer.rename(fixture.root / "offline private layer")
    check((anna / ".local/workspace-path").is_file(), "Missing local profile pointer for team acceptance")
    common_build(ci, "team-head", revision, "team-marker")
    project_release(ci, fixture.root / "ci-release", revision, "team-head")
    (anna / "marker").write_text("UNCOMMITTED-TEAM-MARKER\n")
    team_image = common_build(anna, "team-head", revision, "team-marker")
    check(command("docker", "run", "--rm", team_image, "cat", "/home/dev/.team-proof") == "team-head",
          "Team image used the local build context instead of the pinned dotfile")
    project_release(anna, fixture.root / "anna-release", revision, "team-head")
    (anna / "marker").write_text("team-head\n")
    app_clean(anna, revision)
    fixture.down(anna)
    fixture.down(ben)
    note("Verified rebuild, VM dry run, team build and release with private sources unavailable")
    return app


def fixed_binding(fixture, app, host):
    first, second = [fixture.clone(app, f"fixed-{name}") for name in ("first", "second")]
    reserve = command("docker", "run", "-d", "--rm", "-p", "8080", "alpine:3.22", "sleep", "60")
    try:
        port = int(command("docker", "port", reserve, "8080").splitlines()[0].rsplit(":", 1)[1])
    finally:
        command("docker", "stop", reserve)
    for path in (first, second):
        service = team_service()
        service["ports"] = [f"0.0.0.0:{port}:8080"]
        (path / "compose.yaml").write_text(yaml.safe_dump({"services": {"team-http": service}}))
    make(first, "up")
    expect_service(host, port, "team-service")
    log = make(second, "up", failure=True)
    check(str(port) in log and ("allocated" in log or "address already in use" in log), "Expected a fixed host port conflict")
    expect_service(host, port, "team-service")
    note("Verified fixed host port collision while the first service continued running")


def adjacent_sources(fixture):
    directory = fixture.root / "adjacent sources"
    directory.mkdir()
    layer = directory / "org-layer"
    layer.mkdir()
    git(layer, "init", "-q", "-b", "main")
    manifest(layer / "layer.yaml", contributes={"dockerfile": "Dockerfile"})
    make_marker(layer, "org-a", "adjacent-marker")
    first = commit(layer, "Adjacent Git revision A")
    app = fixture.generate("adjacent-app", directory=directory)
    doc = read_profile(app / "workspace.yaml")
    doc["layers"] = [{"id": "adjacent", "source": "../org-layer", "branch": "main"}]
    (app / "workspace.yaml").write_text(yaml.safe_dump(doc))
    make(app, "update")
    revision = commit(app, "Pin adjacent A from HEAD")
    make_marker(layer, "org-b", "adjacent-marker")
    second = commit(layer, "Adjacent Git revision B")
    (layer / "marker").write_text("org-dirty\n")
    image = common_build(app, "org-a", revision, "adjacent-marker")
    provenance = project_release(app, fixture.root / "adjacent-release", revision)
    check(any(item["commit"] == first for item in provenance["layers"]), "Missing provenance for the adjacent layer")

    backup = fixture.root / "offline-org"
    layer.rename(backup)
    command("docker", "image", "rm", image)
    output = fixture.root / "failed-adjacent-release"
    builds = make(app, "build", "SCOPE=team", failure=True)
    releases = make(app, "release", f"OUT={output}", failure=True)
    for log in (builds, releases):
        check(str(layer) in log and first in log, "Diagnostic does not identify the adjacent source and commit A")
    check(not output.exists(), "Release produced artifacts for an unreachable source")
    command("docker", "image", "inspect", image, failure=True)
    git(directory, "clone", "-q", "--depth", "1", backup.as_uri(), str(layer))
    check(git(layer, "rev-parse", "HEAD") == second, "Shallow clone is missing commit B")
    git(layer, "cat-file", "-e", first, failure=True)
    backup.rename(fixture.root / "disconnected-org")
    output = fixture.root / "failed-shallow-release"
    log = make(app, "release", f"OUT={output}", failure=True)
    check(str(layer) in log and first in log and not output.exists(),
          "Release failed to diagnose missing commit A or produced artifacts")
    note("Verified adjacent commit A, source failure and a missing Git object in a shallow clone")


def vm_acceptance(fixture):
    app = fixture.generate("vm")
    fixture.cleanup.callback(fixture.down, app)
    make(app, "up")
    dev(app, "sh", "-ec", "test -S /var/run/docker.sock && test -r /dev/kvm && test -w /dev/kvm && docker info >/dev/null")
    script = ".agents/skills/provision-vm/scripts/provision-vm.py"
    # The probe runs inside the development container; the published loopback
    # address belongs to the host. Check QEMU and the console from its sibling.
    probe = ('docker exec "$PROVISION_VM_CONTAINER" sh -ec '
             "'until pgrep -f \"^qemu-system-\" >/dev/null && curl -fsS -o /dev/null "
             "http://127.0.0.1:8006/; do sleep 2; done'")
    output = command("docker", "compose", "--project-directory", ".", "-f", ".local/compose.json",
                     "exec", "-T", "dev", "python3", script, "alpine", "--test-command",
                     "timeout", "600", "sh", "-ec", probe, cwd=app)
    project = json.JSONDecoder().raw_decode(output.lstrip())[0]["name"]
    for kind in ("container", "network", "volume"):
        options = ["-a"] if kind == "container" else []
        remaining = command("docker", kind, "ls", *options, "-q", "--filter",
                            f"label=com.docker.compose.project={project}")
        check(not remaining, f"Test resource still present after cleanup: {kind} {remaining}")
    check(not any((app / ".local/vm-tests").iterdir()), "Local test configuration remains after cleanup")
    note("Verified the QEMU process, web console and test project cleanup")


def sandbox_acceptance(fixture):
    app = fixture.generate("sandbox")
    fixture.cleanup.callback(fixture.down, app)
    endpoint = command("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    docker_config = str(fixture.root / "sandbox-docker-config")
    context = "sandbox-acceptance"
    command("docker", "context", "create", context, "--docker", f"host={endpoint}",
            env={**ENV, "DOCKER_CONFIG": docker_config})
    # An explicitly empty TLS flag must still interpolate as empty. The
    # local plain Unix endpoint uses no TLS client configuration.
    docker_values = {"DOCKER_HOST": endpoint, "DOCKER_CONTEXT": context, "DOCKER_TLS": "",
                     "DOCKER_TLS_VERIFY": "", "DOCKER_CERT_PATH": "/fixture-missing-certificates"}
    ENV.update(DOCKER_CONFIG=docker_config, **docker_values)
    with (app / "Dockerfile").open("a") as dockerfile:
        dockerfile.write("\nUSER root\nRUN npm install --global @openai/codex@0.171.0\nUSER dev\n")
    (app / "compose.yaml").write_text(yaml.safe_dump({"services": {
        "dev": {"depends_on": ["helper"], "environment": {
            f"INTERPOLATED_{key}": "${" + key + "-missing}" for key in docker_values}},
        "helper": {"image": "alpine:3.22", "command": ["sleep", "infinity"]},
    }}))
    commit(app, "Sandbox acceptance fixture")
    (app / ".local").mkdir(exist_ok=True)
    mode = app / ".local/sandbox"
    mode.write_text("on\n")
    make(app, "up")
    for key, value in docker_values.items():
        check(dev(app, "printenv", f"INTERPOLATED_{key}") == value, f"Compose changed the value of {key}")
    dev(app, "sh", "-ec", 'test "$(id -un)" = dev && echo live > "$HOME/.sandbox-proof"')
    dev(app, "bwrap", "--unshare-user", "--unshare-pid", "--unshare-net", "--ro-bind", "/", "/",
        "--dev", "/dev", "--proc", "/proc", "--", "/bin/true")
    dev(app, "codex", "sandbox", "--", "/bin/true")
    dev(app, "codex", "sandbox", "-c", 'sandbox_mode="read-only"', "--",
        "/bin/sh", "-ec", "if touch /workspace/.sandbox-write; then exit 1; fi")
    check(not (app / ".sandbox-write").exists(), "The Codex sandbox allowed a write")

    container = compose(app, "ps", "-q", "dev")
    helper = compose(app, "ps", "-q", "helper")
    info, other = json.loads(command("docker", "inspect", container, helper))
    profile = "devenv-agent-delivery-v1"
    check(info["AppArmorProfile"] == profile and other["AppArmorProfile"] != profile,
          "AppArmor profile must apply exclusively to dev")
    check(not info["HostConfig"]["Privileged"] and not info["HostConfig"]["CapAdd"],
          "Workspace sandbox started with privileges or additional capabilities")
    check(any(option.startswith("seccomp={") for option in info["HostConfig"]["SecurityOpt"]),
          "Seccomp profile was not applied")
    for key in ("MaskedPaths", "ReadonlyPaths"):
        expected = [path for path in other["HostConfig"][key]
                    if path != "/proc" and not path.startswith("/proc/")]
        check(info["HostConfig"][key] == expected, f"Docker defaults for {key} changed unexpectedly")

    make(app, "editor")
    container = compose(app, "ps", "-q", "dev")
    sessions(app, "tmux", "/bin/bash")
    check(compose(app, "ps", "-q", "dev") == container, "Entry points used different dev containers")
    make(app, "stop")
    make(app, "up")
    check(compose(app, "ps", "-q", "dev") == container, "Restart changed the dev container")

    editor = json.loads((app / ".devcontainer/devcontainer.json").read_text())
    hooks = [editor[name] for name in ("postStartCommand", "postAttachCommand")]
    for hook in hooks:
        dev(app, *hook)
    # Simulate an editor rebuilding the Compose service after initializeCommand.
    compose(app, "up", "-d", "--no-build", "--no-deps", "--force-recreate", "dev")
    check(compose(app, "ps", "-q", "dev") != container, "Editor fixture did not recreate dev")
    for hook in hooks:
        diagnosis = compose(app, "exec", "-T", "--user", editor["remoteUser"], "dev", *hook, failure=True)
        check(all(part in diagnosis for part in ("make down", "make up", "Reopen in Container")),
              "Editor hook did not provide recovery instructions")
    make(app, "down")
    make(app, "editor")
    container = compose(app, "ps", "-q", "dev")
    helper = compose(app, "ps", "-q", "helper")
    for hook in hooks:
        dev(app, *hook)

    mode.write_text("off\n")
    make(app, "up")
    portable = compose(app, "ps", "-q", "dev")
    check(portable != container and compose(app, "ps", "-q", "helper") == helper,
          "Switching sandbox modes recreated unexpected services")
    portable_info, = json.loads(command("docker", "inspect", portable))
    check(portable_info["AppArmorProfile"] == other["AppArmorProfile"],
          "Portable configuration uses a sandbox profile")
    for key in ("MaskedPaths", "ReadonlyPaths"):
        check(portable_info["HostConfig"][key] == other["HostConfig"][key],
              f"Portable configuration differs from the Docker default for {key}")
    for hook in hooks:
        dev(app, *hook)
    check(dev(app, "cat", "/home/dev/.sandbox-proof") == "live", "Home volume did not survive the sandbox mode switch")
    make(app, "down")
    check(not compose(app, "ps", "-a", "-q"), "Containers remain after make down")
    note("Verified Bubblewrap, Codex filesystem protection, service isolation and workspace entry points")


def main():
    require()
    base = Path(os.environ.get("ACCEPTANCE_TMPDIR", ROOT.parent)).resolve()
    if base.is_relative_to(ROOT):
        raise RuntimeError("ACCEPTANCE_TMPDIR must be outside the template checkout")
    host = os.environ.get("ACCEPTANCE_DOCKER_HOST", "127.0.0.1")
    agent_base = Path(os.environ.get("DEVENV_SSH_AGENT_RUNTIME_DIR") or base)
    with (tempfile.TemporaryDirectory(prefix="wa-", dir=base) as temporary,
          tempfile.TemporaryDirectory(prefix="wa-relays-", dir=agent_base) as agents,
          ExitStack() as cleanup):
        relay_root = Path(agents)
        ENV["DEVENV_SSH_AGENT_RUNTIME_DIR"] = agents
        cleanup.callback(wait, lambda: not list(relay_root.glob("*/socket/agent.sock")),
                         "Workspace fixture SSH agent relays did not retire")
        fixture = Fixtures(Path(temporary), cleanup)
        if sys.argv[1:] == ["--vms"]:
            vm_acceptance(fixture)
            return
        if sys.argv[1:] == ["--sandbox"]:
            sandbox_acceptance(fixture)
            return
        with ssh_fixture(fixture) as (parent, env, fingerprint):
            ssh_generation(fixture, parent, env)
            app = lifecycle(fixture, host, env, fingerprint)
        fixed_binding(fixture, app, host)
        adjacent_sources(fixture)
    note("Workspace acceptance checks passed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Acceptance failed: {error}") from None
