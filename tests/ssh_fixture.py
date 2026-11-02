"""Isolated real OpenSSH server fixture for SSH target tests.

The fixture starts a real ``sshd`` on an unprivileged localhost port with
generated host and user keys, an isolated ``known_hosts`` and an isolated
``$HOME/.ssh/config``. The server provides the mandatory Linux shell
utilities and deliberately needs no mdma, Python or rsync on the "remote"
side; the remote root is an ordinary directory owned by the invoking user.

Requirements and skipping:

* ``sshd`` is discovered through ``MDMA_TEST_SSHD`` or the usual system
  paths. Environments without a runnable server skip the SSH tests.
* ``MDMA_TEST_SSHD_LIBS`` optionally prepends a library directory for the
  server process (used by user-space test harnesses that run sshd without
  root).
* A non-root sshd can only authenticate the invoking user; the fixture
  therefore never creates extra accounts.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import time

SSHD_CANDIDATES = (
    os.environ.get("MDMA_TEST_SSHD"),
    "/usr/sbin/sshd",
    "/usr/local/sbin/sshd",
    shutil.which("sshd"),
)

STARTUP_TIMEOUT = 10.0


class SshServerUnavailable(RuntimeError):
    """No runnable sshd is available in this environment."""


class LocalRootAccess:
    """Remote-root interface realized locally (server root == local path).

    The external-server fixture (``tests.remote_ssh_fixture``) implements
    the same methods over real SSH so assertions can stay transport-
    agnostic instead of reading server paths as local paths.
    """

    base: str

    def create_root(self, prefix: str = "root") -> str:
        import uuid

        path = os.path.join(self.base, "roots", f"{prefix}-{uuid.uuid4().hex[:12]}")
        os.makedirs(path, exist_ok=True)
        return path

    def remove_root(self, path: str) -> None:
        import shutil

        if os.path.isdir(path):
            shutil.rmtree(path)

    def exists(self, path: str) -> bool:
        return os.path.exists(path)

    def read_bytes(self, path: str) -> bytes:
        with open(path, "rb") as stream:
            return stream.read()

    def write_bytes(self, path: str, data: bytes) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as stream:
            stream.write(data)

    def listdir(self, path: str) -> list[str]:
        return sorted(os.listdir(path))

    def walk(self, path: str) -> list[tuple[str, bool]]:
        """Return (relative_path, is_dir) tuples, excluding the root itself."""
        entries: list[tuple[str, bool]] = []
        for directory, subdirs, names in os.walk(path):
            rel = os.path.relpath(directory, path)
            for name in subdirs:
                entries.append((os.path.join(rel, name) if rel != "." else name, True))
            for name in names:
                entries.append((os.path.join(rel, name) if rel != "." else name, False))
        return entries


def find_sshd() -> str | None:
    for candidate in SSHD_CANDIDATES:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class SshServer(LocalRootAccess):
    """A real OpenSSH server plus everything a client needs to trust it."""

    def __init__(self, base: str, extra_config: str = "", server_env: dict[str, str] | None = None):
        self.base = base
        self.ssh_executable = find_sshd()
        if self.ssh_executable is None:
            raise SshServerUnavailable("no sshd executable is available")
        self.extra_config = extra_config
        self.server_env = dict(server_env or {})
        self.port = free_port()
        self.host = "127.0.0.1"
        self.user = os.environ.get("USER") or os.environ.get("LOGNAME") or "root"
        self.keys = os.path.join(base, "keys")
        self.home = os.path.join(base, "home")
        self.root = os.path.join(base, "target-root")
        self.host_key = os.path.join(self.keys, "ssh_host_ed25519_key")
        self.user_key = os.path.join(self.keys, "id_ed25519")
        self.known_hosts = os.path.join(self.home, ".ssh", "known_hosts")
        self.config = os.path.join(base, "sshd_config")
        self.log = os.path.join(base, "sshd.log")
        self.process: subprocess.Popen | None = None

    # -- lifecycle -------------------------------------------------------

    def start(self) -> None:
        self._prepare_directories()
        self._generate_keys()
        self._write_config()
        self._launch()
        self._await_listening()

    def stop(self) -> None:
        if self.process is None:
            return
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:  # pragma: no cover - defensive
            self.process.kill()
            self.process.wait(timeout=5)
        self.process = None

    def __enter__(self) -> SshServer:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -- preparation -----------------------------------------------------

    def _prepare_directories(self) -> None:
        os.makedirs(self.keys, mode=0o700, exist_ok=True)
        os.makedirs(os.path.join(self.home, ".ssh"), mode=0o700, exist_ok=True)
        os.makedirs(self.root, exist_ok=True)

    def _generate_keys(self) -> None:
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.host_key],
            check=True,
        )
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.user_key],
            check=True,
        )
        shutil.copyfile(self.user_key + ".pub", os.path.join(self.keys, "authorized_keys"))
        public = subprocess.run(
            ["ssh-keygen", "-y", "-f", self.host_key],
            check=True,
            capture_output=True,
        ).stdout.decode().strip()
        with open(self.known_hosts, "w", encoding="ascii") as stream:
            stream.write(f"[{self.host}]:{self.port} {public}\n")
        os.chmod(self.known_hosts, 0o600)

    def _write_config(self) -> None:
        body = (
            f"Port {self.port}\n"
            f"ListenAddress {self.host}\n"
            f"HostKey {self.host_key}\n"
            f"PidFile {os.path.join(self.base, 'sshd.pid')}\n"
            f"AuthorizedKeysFile {os.path.join(self.keys, 'authorized_keys')}\n"
            "UsePAM no\n"
            "PasswordAuthentication no\n"
            "KbdInteractiveAuthentication no\n"
            "PubkeyAuthentication yes\n"
            "PermitRootLogin no\n"
            "StrictModes no\n"
            "AllowAgentForwarding no\n"
            "X11Forwarding no\n"
            "PrintMotd no\n"
            "LogLevel ERROR\n"
        )
        if self.extra_config:
            body += self.extra_config.rstrip("\n") + "\n"
        with open(self.config, "w", encoding="utf-8") as stream:
            stream.write(body)

    def _launch(self) -> None:
        environment = dict(os.environ)
        if self.server_env:
            environment.update(self.server_env)
        libraries = os.environ.get("MDMA_TEST_SSHD_LIBS")
        if libraries:
            environment["LD_LIBRARY_PATH"] = libraries
        with open(self.log, "ab") as log:
            self.process = subprocess.Popen(
                [self.ssh_executable, "-D", "-e", "-f", self.config, "-E", self.log],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                env=environment,
            )

    def _await_listening(self) -> None:
        deadline = time.monotonic() + STARTUP_TIMEOUT
        while time.monotonic() < deadline:
            if self.process is not None and self.process.poll() is not None:
                self._fail_startup()
            try:
                with socket.create_connection((self.host, self.port), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.1)
        self._fail_startup()

    def _fail_startup(self) -> None:
        try:
            with open(self.log, encoding="utf-8", errors="replace") as stream:
                detail = stream.read()[-500:]
        except OSError:  # pragma: no cover - defensive
            detail = ""
        self.stop()
        raise SshServerUnavailable(f"test sshd did not start: {detail.strip()}")

    # -- client helpers ---------------------------------------------------

    def write_client_config(self, host_alias: str = "mdma-test") -> str:
        """Write an isolated ``~/.ssh/config`` and return the host alias."""
        directory = os.path.join(self.home, ".ssh")
        os.makedirs(directory, mode=0o700, exist_ok=True)
        body = (
            f"Host {host_alias}\n"
            f"    HostName {self.host}\n"
            f"    Port {self.port}\n"
            f"    User {self.user}\n"
            f"    IdentityFile {self.user_key}\n"
            "    IdentitiesOnly yes\n"
            f"    UserKnownHostsFile {self.known_hosts}\n"
            "    GlobalKnownHostsFile /dev/null\n"
        )
        path = os.path.join(directory, "config")
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(body)
        os.chmod(path, 0o600)
        return host_alias

    def options(self) -> tuple[tuple[str, str], ...]:
        """Explicit client options for backends constructed without a HOME."""
        return (
            ("IdentityFile", self.user_key),
            ("IdentitiesOnly", "yes"),
            ("UserKnownHostsFile", self.known_hosts),
            ("GlobalKnownHostsFile", "/dev/null"),
        )


class TemporarySshServer:
    """Context manager creating a temporary fixture directory per server."""

    def __init__(self, **kwargs: object):
        self._kwargs = kwargs
        self._tmp: tempfile.TemporaryDirectory | None = None
        self.server: SshServer | None = None

    def __enter__(self) -> SshServer:
        self._tmp = tempfile.TemporaryDirectory(prefix="mdma-ssh-")
        self.server = SshServer(self._tmp.name, **self._kwargs)  # type: ignore[arg-type]
        try:
            self.server.start()
        except SshServerUnavailable:
            self._tmp.cleanup()
            raise
        return self.server

    def __exit__(self, *exc_info: object) -> None:
        if self.server is not None:
            self.server.stop()
        if self._tmp is not None:
            self._tmp.cleanup()
