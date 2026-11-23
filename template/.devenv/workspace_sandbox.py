"""Select the workspace sandbox policy and apply it during Compose creation."""

from contextlib import contextmanager, suppress
from dataclasses import dataclass
import hashlib
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import platform
import re
import socket
from socketserver import ThreadingMixIn, UnixStreamServer
import subprocess
import tempfile
from threading import Lock, Thread
from urllib.parse import urlsplit


PROFILE = "devenv-agent-delivery-v1"
LABEL = "io.devenv.sandbox"
POLICY = Path(__file__).resolve().parent / "sandbox"
CREATE = re.compile(r"(?:/v[0-9]+\.[0-9]+)?/containers/create")
MASKS = ("MaskedPaths", "ReadonlyPaths")
PROBE = """test "$(cat /proc/self/attr/current)" = "$1 (enforce)" || {
    echo "AppArmor-Profil $1 ist im Dev-Container nicht im Enforce-Modus." >&2
    exit 1
}
exec bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / --dev /dev --proc /proc -- /bin/true
"""


def loaded_profile():
    try:
        profiles = Path("/sys/kernel/security/apparmor/profiles").read_text().splitlines()
    except OSError:
        # The kernel listing is often only readable by root.
        return None
    return f"{PROFILE} (enforce)" in profiles


def installed_profile():
    try:
        return Path("/etc/apparmor.d", PROFILE).read_bytes() == (POLICY / "apparmor.profile").read_bytes()
    except OSError:
        return False


def docker_output(docker, *args):
    return subprocess.check_output([docker, *args], text=True, stderr=subprocess.PIPE).strip()


def select(docker, local):
    mode = os.environ.get("DEVENV_SANDBOX")
    if mode is None:
        setting = local / "sandbox"
        if setting.is_symlink() or setting.exists() and not setting.is_file():
            raise ValueError(f"Unerwarteter lokaler Pfad: {setting}")
        mode = setting.read_text().strip() if setting.is_file() else "auto"
    if mode not in ("auto", "on", "off"):
        raise ValueError("DEVENV_SANDBOX muss auto, on oder off sein")
    if mode == "off":
        return None
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        if mode == "auto":
            return None
        raise ValueError("DEVENV_SANDBOX=on benötigt einen Linux-amd64-Docker-Host")
    loaded = loaded_profile()
    if mode == "auto" and not (loaded or loaded is None and installed_profile()):
        return None
    if loaded is False:
        raise ValueError(f"AppArmor-Profil {PROFILE} im Enforce-Modus laden. Siehe README.md.")
    try:
        endpoint = docker_output(docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        if not endpoint.startswith("unix:///") or not Path(endpoint[7:]).is_socket():
            if mode == "auto":
                return None
            raise ValueError("DEVENV_SANDBOX=on benötigt den lokalen Docker-Unix-Socket")
        info = json.loads(docker_output(docker, "info", "--format",
                                        '{"OSType":{{json .OSType}},"Architecture":{{json .Architecture}},'
                                        '"SecurityOptions":{{json .SecurityOptions}},'
                                        '"OperatingSystem":{{json .OperatingSystem}}}'))
    except subprocess.CalledProcessError:
        raise ValueError("Docker-Daemon für die Workspace-Sandbox nicht erreichbar") from None
    options = {option.split(",", 1)[0] for option in info["SecurityOptions"] or []}
    if (info["OSType"] != "linux" or info["Architecture"] not in ("x86_64", "amd64")
            or not {"name=apparmor", "name=seccomp"}.issubset(options)
            or options & {"name=rootless", "name=userns"} or info["OperatingSystem"] == "Docker Desktop"):
        if mode == "auto":
            return None
        raise ValueError("DEVENV_SANDBOX=on benötigt rootful Docker auf Linux-amd64 mit AppArmor und Seccomp")
    return Sandbox(docker, endpoint[7:])


def security_key(option):
    return re.split("[=:]", option, maxsplit=1)[0]


@dataclass(frozen=True)
class Sandbox:
    docker: str
    endpoint: str

    def configure(self, dev):
        self.require_private_pid(dev.get("privileged"), dev.get("pid"), dev.get("cap_add"))
        options = dev.get("security_opt") or []
        if any(security_key(option) in ("apparmor", "seccomp", "systempaths") for option in options):
            raise ValueError("DEVENV_SANDBOX kollidiert mit security_opt des dev-Dienstes")
        dev["security_opt"] = [
            *options, f"apparmor={PROFILE}", f"seccomp={str(POLICY / 'seccomp.json').replace('$', '$$')}",
        ]
        # Changing either policy changes the Compose service hash and triggers recreation.
        digest = hashlib.sha256((POLICY / "apparmor.profile").read_bytes())
        digest.update((POLICY / "seccomp.json").read_bytes())
        dev.setdefault("labels", {})[LABEL] = f"v1-{digest.hexdigest()}"

    @staticmethod
    def require_private_pid(privileged, pid, capabilities):
        if privileged or pid not in (None, "", "private") or any(
                cap.upper().removeprefix("CAP_") in ("ALL", "SYS_ADMIN") for cap in capabilities or []):
            raise ValueError("DEVENV_SANDBOX setzt einen privaten PID-Namespace ohne privileged oder SYS_ADMIN voraus")

    def default_masks(self, image):
        # Never start the probe. A real Engine create records the daemon's
        # defaults including host-dependent paths such as CPU thermal masks.
        container = docker_output(self.docker, "create", "--pull", "never", "--network", "none",
                                  "--entrypoint", "/bin/true", "--", image)
        try:
            defaults = json.loads(docker_output(self.docker, "container", "inspect",
                                                "--format", "{{json .HostConfig}}", container))
        finally:
            docker_output(self.docker, "rm", "-v", container)
        return scoped_masks(defaults)

    def verify(self, compose):
        result = subprocess.run([*compose, "exec", "-T", "dev", "sh", "-ec", PROBE, "sh", PROFILE])
        if result.returncode:
            raise ValueError("Workspace-Sandbox fehlgeschlagen. AppArmor-Hostprofil und Bubblewrap prüfen. "
                             "Nach einem externen Compose-Recreate mit make down und make up neu erstellen.")

    @contextmanager
    def engine_environment(self, project, service):
        # Avoid the checkout mount and the Unix socket's short path limit.
        with tempfile.TemporaryDirectory(prefix="devenv-engine-", dir="/tmp") as directory:
            path = str(Path(directory, "engine.sock"))
            with EngineAdapter(path, self, project, service["labels"][LABEL]) as server:
                worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
                worker.start()
                try:
                    env = {key: value for key, value in os.environ.items()
                           if key not in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH")}
                    yield {**env, "DOCKER_HOST": f"unix://{path}"}
                finally:
                    server.shutdown()
                    worker.join()


def scoped_masks(defaults):
    result = {}
    for key in MASKS:
        paths = defaults.get(key)
        if not paths or not isinstance(paths, list) or not all(
                isinstance(path, str) and path.startswith("/") for path in paths):
            raise ValueError(f"Keine brauchbaren Docker-Vorgaben für {key}")
        result[key] = [path for path in paths if path != "/proc" and not path.startswith("/proc/")]
    if not result["MaskedPaths"]:
        raise ValueError("Keine Docker-Maskierungen außerhalb von /proc gefunden")
    return result


def pipe(read, target):
    try:
        while data := read(65536):
            target.sendall(data)
    except OSError:
        pass
    finally:
        with suppress(OSError):
            target.shutdown(socket.SHUT_WR)


class EngineAdapter(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True

    def __init__(self, path, sandbox, project, label):
        self.sandbox = sandbox
        self.project = project
        self.label = label
        self.masks = None
        self.lock = Lock()
        self.seccomp = json.loads((POLICY / "seccomp.json").read_text())
        super().__init__(path, EngineRequest)

    def apply(self, document):
        labels = document.get("Labels") or {}
        if (labels.get("com.docker.compose.project") != self.project
                or labels.get("com.docker.compose.service") != "dev"
                or labels.get("com.docker.compose.oneoff", "").lower() == "true"):
            return False
        if labels.get(LABEL) != self.label:
            raise ValueError("Workspace-Sandbox-Markierung des dev-Dienstes fehlt")
        host = document["HostConfig"]
        self.sandbox.require_private_pid(host.get("Privileged"), host.get("PidMode"), host.get("CapAdd"))
        options = [re.split("[=:]", option, maxsplit=1) for option in host.get("SecurityOpt") or []
                   if security_key(option) in ("apparmor", "seccomp", "systempaths")]
        profiles = [value for key, value in options if key == "apparmor"]
        seccomp = [json.loads(value) for key, value in options if key == "seccomp"]
        if (profiles != [PROFILE] or seccomp != [self.seccomp] or len(options) != 2
                or any(host.get(key) is not None for key in MASKS)):
            raise ValueError("Unerwartete Sicherheitsoptionen des dev-Dienstes")
        with self.lock:
            if self.masks is None:
                self.masks = self.sandbox.default_masks(document["Image"])
        host.update(self.masks)
        return True


class EngineRequest(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # Docker requests may contain credentials and runtime environment values.
        pass

    def forward(self):
        body = None
        if self.command == "POST" and CREATE.fullmatch(urlsplit(self.path).path):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16 * 1024 * 1024 or self.headers.get("Transfer-Encoding"):
                    raise ValueError("Docker-Create-Anfrage mit ungültiger Länge")
                body = self.rfile.read(length)
                document = json.loads(body)
                if self.server.apply(document):
                    body = json.dumps(document, separators=(",", ":")).encode()
            except (KeyError, TypeError, AttributeError, ValueError, OSError, subprocess.CalledProcessError):
                self.failure(500, "Workspace-Sandbox konnte die Docker-Create-Anfrage nicht vorbereiten. "
                             "Sicherheitsoptionen und Docker-Standardmasken prüfen.")
                return

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as daemon:
            try:
                daemon.connect(self.server.sandbox.endpoint)
            except OSError:
                self.failure(502, "Docker-Endpunkt für die Workspace-Sandbox nicht erreichbar.")
                return
            # Each ordinary request gets a new connection so a later create
            # can never travel through an already forwarded keep-alive stream.
            # BuildKit and other upgraded streams keep the original framing.
            excluded = {"proxy-connection"}
            upgrade = self.headers.get("Upgrade")
            if not upgrade:
                excluded.add("connection")
            if body is not None:
                excluded.add("content-length")
            headers = [f"{key}: {value}\r\n" for key, value in self.headers.items()
                       if key.lower() not in excluded]
            if not upgrade:
                headers.append("Connection: close\r\n")
            if body is not None:
                headers.append(f"Content-Length: {len(body)}\r\n")
            try:
                daemon.sendall((self.requestline + "\r\n" + "".join(headers) + "\r\n").encode("iso-8859-1"))
                if body is not None:
                    daemon.sendall(body)
                sender = Thread(target=pipe, args=(self.rfile.read1, daemon), daemon=True)
                sender.start()
                try:
                    pipe(daemon.recv, self.connection)
                finally:
                    with suppress(OSError):
                        self.connection.shutdown(socket.SHUT_RD)
                    with suppress(OSError):
                        daemon.shutdown(socket.SHUT_WR)
                    sender.join()
            except OSError:
                pass

    def failure(self, status, message):
        body = json.dumps({"message": message}).encode()
        self.send_response_only(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = forward
