"""Keep a checkout's container socket stable while its host SSH agent changes."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time


MOUNT = Path("/run/devenv-ssh-agent")
SOCKET = "agent.sock"
CONNECT_TIMEOUT = 0.5
START_TIMEOUT = 5
IDLE_INTERVAL = 0.5
RETRY_INTERVAL = 10


def checked_directory(path, *, private=False):
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    if private:
        safe = info.st_uid == os.getuid() and mode == 0o700
    else:
        safe = info.st_uid in (0, os.getuid()) and (not mode & 0o022 or mode & stat.S_ISVTX)
    if not stat.S_ISDIR(info.st_mode) or not safe:
        raise ValueError(f"Unsafe SSH agent runtime directory: {path}")


def open_private(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600:
        return fd
    os.close(fd)
    raise ValueError(f"Unsafe SSH agent state file: {path}")


def socket_identity(info):
    return info.st_dev, info.st_ino, info.st_uid, info.st_ctime_ns


@dataclass(frozen=True)
class AgentSocket:
    path: Path
    identity: tuple[int, int, int, int]

    @classmethod
    def observe(cls, candidate):
        path = Path(candidate).resolve(strict=True)
        return cls(path, socket_identity(path.lstat()))


def connect_agent(target, listener):
    fd = os.open(target.path, os.O_PATH | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISSOCK(info.st_mode) or socket_identity(info) != target.identity:
            raise ValueError(f"SSH agent socket changed: {target.path}")
        try:
            same = os.path.samestat(info, listener.stat())
        except FileNotFoundError:
            same = False
        if same:
            raise ValueError("An SSH agent relay cannot forward to itself")
        connection = socket.socket(socket.AF_UNIX)
        try:
            connection.settimeout(CONNECT_TIMEOUT)
            # Use the verified inode even if the pathname is replaced before connect().
            connection.connect(f"/proc/self/fd/{fd}")
            connection.settimeout(None)
            return connection
        except BaseException:
            connection.close()
            raise
    finally:
        os.close(fd)


def forward(source, destination):
    try:
        while data := source.recv(65536):
            destination.sendall(data)
        destination.shutdown(socket.SHUT_WR)
    except OSError:
        for connection in (source, destination):
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Relay:
    def __init__(self, directory):
        self.directory = directory
        self.sockets = directory / "socket"
        self.listener = self.sockets / SOCKET
        self.target = directory / "target"

    @classmethod
    def for_checkout(cls, checkout, *, create=True):
        checkout = checkout.resolve()
        parent = Path(os.environ.get("DEVENV_SSH_AGENT_RUNTIME_DIR") or "/tmp")
        if not parent.is_absolute() or ".." in parent.parts:
            raise ValueError("DEVENV_SSH_AGENT_RUNTIME_DIR must be an absolute path without '..'")
        # Linux treats two leading slashes as the same root as a single slash.
        if parent.anchor == "//":
            parent = Path("/", *parent.parts[1:])
        if parent.is_relative_to(checkout):
            raise ValueError("The SSH agent runtime directory must be outside the checkout")
        for directory in (*reversed(parent.parents), parent):
            checked_directory(directory)
        checkout_id = hashlib.sha256(os.fsencode(checkout)).hexdigest()[:32]
        relay = cls(parent / f"devenv-ssh-{os.getuid()}-{checkout_id}")
        if relay.directory.is_relative_to(checkout):
            raise ValueError("The SSH agent runtime directory must be outside the checkout")
        for directory in (relay.directory, relay.sockets):
            if create:
                directory.mkdir(mode=0o700, exist_ok=True)
            try:
                checked_directory(directory, private=True)
            except FileNotFoundError:
                if not create:
                    return None
                raise
        return relay

    @contextmanager
    def lock(self, name, *, blocking=True):
        fd = open_private(self.directory / name, os.O_CREAT | os.O_RDWR)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError:
                yield None
            else:
                yield fd
        finally:
            os.close(fd)

    def read_target(self):
        try:
            fd = open_private(self.target, os.O_RDONLY)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(file.fileno())
            saved = file.read()
        if saved.startswith(b"/"):
            # A path-only selection cannot establish the accepted socket's identity.
            return None
        try:
            path, identity = json.loads(saved)
            if (not isinstance(path, str) or not Path(path).is_absolute() or not isinstance(identity, list)
                    or len(identity) != 4 or any(type(value) is not int for value in identity)):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError(f"Invalid SSH agent target in {self.target}") from None
        return AgentSocket(Path(path), tuple(identity)), (info.st_ino, info.st_ctime_ns)

    def publish(self, target):
        fd, name = tempfile.mkstemp(dir=self.directory)
        temp = Path(name)
        try:
            with os.fdopen(fd, "w", encoding="ascii") as output:
                json.dump((str(target.path), target.identity), output)
            temp.replace(self.target)
        finally:
            temp.unlink(missing_ok=True)

    def reachable(self, target):
        try:
            with connect_agent(target, self.listener):
                return True
        except (OSError, ValueError):
            return False

    def refresh(self, candidate):
        with self.lock("update.lock"):
            previous = self.read_target()
            selected = None
            if candidate:
                try:
                    candidate = AgentSocket.observe(candidate)
                except (OSError, RuntimeError):
                    pass
                else:
                    if self.reachable(candidate):
                        selected = candidate
            if selected is None and (previous is None or not self.reachable(previous[0])):
                return
            with self.lock("listener.lock", blocking=False) as lifetime:
                if lifetime is None:
                    self.check_listener()
                else:
                    self.start_listener(lifetime)
            if selected is not None:
                self.publish(selected)

    def clear(self):
        with self.lock("update.lock"):
            try:
                fd = open_private(self.target, os.O_RDONLY)
            except FileNotFoundError:
                return
            os.close(fd)
            self.target.unlink()

    def check_listener(self):
        # A daemon-visible directory can be longer than a Unix socket address.
        fd = os.open(self.sockets, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(CONNECT_TIMEOUT)
                probe.connect(f"/proc/self/fd/{fd}/{SOCKET}")
        finally:
            os.close(fd)

    def start_listener(self, lifetime):
        reader, writer = os.pipe()
        try:
            try:
                process = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()),
                                            str(lifetime), str(writer)], cwd=self.sockets,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, start_new_session=True,
                                           pass_fds=(lifetime, writer))
            finally:
                os.close(writer)
            ready = os.read(reader, 4096) if select.select([reader], [], [], START_TIMEOUT)[0] else b""
            if ready != b"ready":
                process.kill()
                process.wait()
                raise ValueError(ready.decode(errors="replace") or "SSH agent relay did not become ready")
        finally:
            os.close(reader)

    def proxy(self, client, target):
        with client:
            try:
                upstream = connect_agent(target, self.listener)
            except (OSError, ValueError):
                return
            with upstream:
                writer = threading.Thread(target=forward, args=(upstream, client))
                writer.start()
                forward(client, upstream)
                writer.join()

    def retire(self, selection, workers, server, lifetime):
        with self.lock("update.lock", blocking=False) as update:
            if update is None or any(worker.is_alive() for worker in workers) or self.read_target() != selection:
                return False
            server.close()
            self.listener.unlink()
            fcntl.flock(lifetime, fcntl.LOCK_UN)
            return True

    def serve(self, server, lifetime):
        workers = set()
        previous = None
        checked_at = 0
        failed = False
        while True:
            workers = {worker for worker in workers if worker.is_alive()}
            try:
                client, _ = server.accept()
            except TimeoutError:
                if workers:
                    failed = False
                    continue
                selection = self.read_target()
                now = time.monotonic()
                if selection is None:
                    retiring = True
                elif selection == previous and now - checked_at < RETRY_INTERVAL:
                    continue
                else:
                    reachable = self.reachable(selection[0])
                    retiring = not reachable and failed and selection == previous
                    previous, checked_at, failed = selection, now, not reachable
                if retiring and self.retire(selection, workers, server, lifetime):
                    return
                continue
            selection = self.read_target()
            if selection is None:
                client.close()
                continue
            failed = False
            worker = threading.Thread(target=self.proxy, args=(client, selection[0]), daemon=True)
            worker.start()
            workers.add(worker)

    def run_listener(self, lifetime, readiness):
        try:
            try:
                info = self.listener.lstat()
            except FileNotFoundError:
                pass
            else:
                if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise ValueError(f"Unsafe SSH agent relay socket: {self.listener}")
                self.listener.unlink()
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(SOCKET)
                try:
                    server.listen()
                    server.settimeout(IDLE_INTERVAL)
                    os.write(readiness, b"ready")
                    os.close(readiness)
                    readiness = None
                    self.serve(server, lifetime)
                finally:
                    if server.fileno() != -1:
                        server.close()
                        self.listener.unlink(missing_ok=True)
        except (OSError, ValueError) as error:
            if readiness is not None:
                os.write(readiness, f"Cannot start SSH agent relay: {error}".encode(errors="replace")[:4096])
            raise


if __name__ == "__main__":
    os.umask(0o177)
    Relay(Path.cwd().parent).run_listener(*map(int, sys.argv[1:]))
