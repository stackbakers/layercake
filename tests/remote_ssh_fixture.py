"""External ssh-test server fixture and deterministic interruption proxy.

``ExternalSshServer`` adapts an externally provisioned minimal ssh-test
service (see ``scripts/testenv/ssh_service.py``) to the same remote-root
interface the localhost fixture implements locally. Assertions must go
through these helpers - a sidecar server's paths are never local paths.

``CuttingProxy`` is a local TCP relay that cuts a live connection at a
deterministic barrier so tests can exercise real mid-write connection
loss (the writer's server-side exit stays unproven).
"""

from __future__ import annotations

import socket
import subprocess
import threading

from mdma.ssh_target import posix_quote
from tests.ssh_fixture import LocalRootAccess


def _q(value: str) -> str:
    """POSIX-quote a remote path (posix_quote returns bytes)."""
    return posix_quote(value).decode("ascii")


class ExternalServerUnavailable(RuntimeError):
    """The external ssh-test service is not reachable or not declared."""


class ExternalSshServer(LocalRootAccess):
    """Handle for one externally provisioned ssh-test service."""

    #: Server-side archive base; tests may point this at a local stub dir.
    remote_base = "/archive"

    def __init__(self, manifest: dict, user: str = "testbash"):
        self.manifest = manifest
        self.user = user
        self.host = manifest["endpoint"]["host"]
        self.port = int(manifest["endpoint"]["port"])
        self.users = manifest["users"]
        self.known_hosts = manifest["known_hosts"]
        self.base = manifest["run_dir"]  # roots live under the owned run dir

    # -- client options ----------------------------------------------------

    def options(self) -> tuple[tuple[str, str], ...]:
        return (
            ("IdentityFile", self.users[self.user]["key"]),
            ("IdentitiesOnly", "yes"),
            ("UserKnownHostsFile", self.known_hosts),
            ("GlobalKnownHostsFile", "/dev/null"),
            ("StrictHostKeyChecking", "yes"),
        )

    def options_for(self, user: str) -> tuple[tuple[str, str], ...]:
        return (
            ("IdentityFile", self.users[user]["key"]),
            ("IdentitiesOnly", "yes"),
            ("UserKnownHostsFile", self.known_hosts),
            ("GlobalKnownHostsFile", "/dev/null"),
            ("StrictHostKeyChecking", "yes"),
        )

    # -- remote command execution -----------------------------------------

    def _exec(
        self,
        argv: list[str],
        input: bytes | None = None,
        timeout: float = 60.0,
    ) -> subprocess.CompletedProcess:
        """Low-level ssh execution; all interface methods go through it."""
        return subprocess.run(
            argv, input=input, capture_output=True, timeout=timeout, check=False
        )

    def run_remote(
        self,
        command: str,
        user: str | None = None,
        timeout: float = 60.0,
        extra_options: tuple[tuple[str, str], ...] = (),
        overrides: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess:
        """Run one command on the test server as ``user``."""
        account = user or self.user
        argv = self._ssh_argv(account, extra_options=extra_options, overrides=overrides)
        argv += [f"{account}@{self.host}", "--", command]
        result = self._exec(argv, timeout=timeout)
        stdout = result.stdout or ""
        stderr = result.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "surrogateescape")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "surrogateescape")
        return subprocess.CompletedProcess(argv, result.returncode, stdout, stderr)

    def _ssh_argv(
        self,
        account: str,
        extra_options: tuple[tuple[str, str], ...] = (),
        overrides: dict[str, str] | None = None,
    ) -> list[str]:
        argv = ["ssh", "-p", str(self.port)]
        merged = dict(self.options_for(account))
        merged.update(overrides or {})
        merged.update(dict(extra_options))
        for option, value in merged.items():
            argv += ["-o", f"{option}={value}"]
        return argv

    # -- remote-root interface (over SSH) ----------------------------------

    def create_root(self, prefix: str = "root") -> str:
        import uuid

        name = f"{prefix}-{uuid.uuid4().hex[:12]}"
        result = self.run_remote(
            f"mkdir -p {_q(self.remote_base)}/{_q(name)}"
        )
        if result.returncode != 0:
            raise ExternalServerUnavailable(f"cannot create remote root: {result.stderr.strip()}")
        return f"{self.remote_base}/{name}"

    def remove_root(self, path: str) -> None:
        self.run_remote(f"rm -rf -- {_q(path)}")

    def exists(self, path: str) -> bool:
        result = self.run_remote(f"test -e {_q(path)}")
        return result.returncode == 0

    def read_bytes(self, path: str) -> bytes:
        result = self.run_remote(f"cat -- {_q(path)}")
        if result.returncode != 0:
            raise FileNotFoundError(path)
        return result.stdout.encode("utf-8", "surrogateescape")

    def write_bytes(self, path: str, data: bytes) -> None:
        directory, _, _name = path.rpartition("/")
        argv = self._ssh_argv(self.user)
        argv += [
            f"{self.user}@{self.host}",
            "--",
            f"mkdir -p {_q(directory)} && cat > {_q(path)}",
        ]
        self._exec(argv, input=data)

    def listdir(self, path: str) -> list[str]:
        result = self.run_remote(f"cd {_q(path)} && ls -1A")
        if result.returncode != 0:
            raise FileNotFoundError(path)
        return sorted(line for line in result.stdout.splitlines() if line)

    def walk(self, path: str) -> list[tuple[str, bool]]:
        result = self.run_remote(
            f"cd {_q(path)} && find . -mindepth 1 -printf '%y %P\\n'"
        )
        if result.returncode != 0:
            raise FileNotFoundError(path)
        entries: list[tuple[str, bool]] = []
        for line in result.stdout.splitlines():
            kind, _, rel = line.partition(" ")
            if rel:
                entries.append((rel, kind == "d"))
        return sorted(entries)


class CuttingProxy:
    """Local TCP relay that serves MANY connections and can cut the writer.

    SSH uses several connections for capability/identity queries before the
    actual write, so the relay keeps accepting; each connection gets its own
    counters. The cut condition is evaluated per connection against that
    connection's own byte counts, so only the ACTIVE WRITING connection is
    severed - idle capability connections are never cut. Server-side writer
    exit is NOT observed, which is exactly the ambiguity remote acceptance
    must face.
    """

    def __init__(self, target_host: str, target_port: int, bind: str = "127.0.0.1"):
        self.target_host = target_host
        self.target_port = target_port
        self.bind = bind
        self.listen_port: int | None = None
        self.up_bytes = 0
        self.down_bytes = 0
        self.cut = threading.Event()
        self.connections = 0
        self._condition = lambda up, down: False
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._active: list[socket.socket] = []
        self._lock = threading.Lock()

    def start(self) -> tuple[str, int]:
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind((self.bind, 0))
        self.listen_port = self._server.getsockname()[1]
        self._server.listen(16)
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self.bind, self.listen_port

    def cut_when(self, condition) -> None:
        self._condition = condition

    def wait_for_cut(self, timeout: float = 60.0) -> bool:
        return self.cut.wait(timeout)

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
            except OSError:  # pragma: no cover - defensive
                pass
            self._server = None
        with self._lock:
            for sock in list(self._active):
                self._sever(sock)

    def _accept_loop(self) -> None:
        assert self._server is not None
        while True:
            try:
                client, _addr = self._server.accept()
            except OSError:  # listener closed: stop serving
                return
            with self._lock:
                self.connections += 1
                self._active.append(client)
            try:
                upstream = socket.create_connection(
                    (self.target_host, self.target_port), timeout=10
                )
            except OSError:
                client.close()
                continue
            with self._lock:
                self._active.append(upstream)
            pumps = [
                threading.Thread(target=self._pump, args=(client, upstream, "up"), daemon=True),
                threading.Thread(target=self._pump, args=(upstream, client, "down"), daemon=True),
            ]
            for pump in pumps:
                pump.start()

    def _pump(self, source: socket.socket, sink: socket.socket, direction: str) -> None:
        """Relay one direction with per-connection counters.

        Each connection starts with its own up/down counts so the cut
        condition applies to the connection that is actually writing, not
        to the aggregate traffic of all SSH connections.
        """
        connection_up = 0
        connection_down = 0
        try:
            while True:
                chunk = source.recv(65536)
                if not chunk:
                    break
                if direction == "up":
                    connection_up += len(chunk)
                    self.up_bytes += len(chunk)
                else:
                    connection_down += len(chunk)
                    self.down_bytes += len(chunk)
                if not self.cut.is_set() and self._condition(connection_up, connection_down):
                    self.cut.set()
                    self._sever(source, sink)
                    return
                sink.sendall(chunk)
        except OSError:
            pass
        finally:
            with self._lock:
                self._active = [s for s in self._active if s is not source and s is not sink]
            try:
                sink.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            try:
                source.close()
            except OSError:
                pass

    @staticmethod
    def _sever(*sockets: socket.socket) -> None:
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass


def load_external_server(manifest_path: str) -> ExternalSshServer:
    """Load the external server from a run manifest or raise explicitly."""
    import json
    import os

    if not manifest_path or not os.path.isfile(manifest_path):
        raise ExternalServerUnavailable(
            f"ssh-test run manifest not found: {manifest_path or 'unset'}"
        )
    with open(manifest_path, encoding="utf-8") as stream:
        manifest = json.load(stream)
    server = ExternalSshServer(manifest)
    try:
        with socket.create_connection((server.host, server.port), timeout=10):
            pass
    except OSError as exc:
        raise ExternalServerUnavailable(
            f"ssh-test service not reachable at {server.host}:{server.port}: {exc}"
        ) from exc
    return server
