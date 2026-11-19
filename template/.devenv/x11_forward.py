"""Relay an OpenSSH loopback X11 listener through a private Unix socket."""
from contextlib import contextmanager
import fcntl
import os
import socket
import struct
import subprocess
import sys
from pathlib import Path
from threading import BoundedSemaphore, Thread


MAX_CONNECTIONS = 32
CLIENT_TIMEOUT = 5


def listener_inode(address, port):
    """Identify the current listener without opening an SSH forwarding channel."""
    ipv6 = address == "::1"
    table = Path("/proc/net/tcp6" if ipv6 else "/proc/net/tcp")
    packed = socket.inet_pton(socket.AF_INET6 if ipv6 else socket.AF_INET, address)
    words = struct.unpack("=4I" if ipv6 else "=I", packed)
    endpoint = "".join(f"{word:08X}" for word in words) + f":{port:04X}"
    try:
        for line in table.read_text().splitlines()[1:]:
            fields = line.split()
            if fields[1] == endpoint and fields[3] == "0A":
                return fields[9]
    except OSError:
        return None
    return None


@contextmanager
def lock(directory):
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(directory / ".lock", flags, 0o600), "r+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def stop(directory):
    """Retire the current relay while holding lock(directory)."""
    for name in ("X0", ".upstream", "Xauthority"):
        (directory / name).unlink(missing_ok=True)


def start(directory, address, port, inode):
    """Install a listener while holding lock(directory)."""
    path = directory / "X0"
    state = directory / ".upstream"
    endpoint = f"{address} {port} {inode}\n"
    if (path.is_socket() and state.is_file()
            and state.read_text() == f"{path.stat().st_ino} {endpoint}"):
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(str(path))
                return
            except ConnectionRefusedError:
                pass

    pending = directory / ".new"
    pending.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as relay:
        relay.bind(str(pending))
        try:
            relay.listen()
            fd = relay.fileno()
            identity = pending.stat().st_ino
            # The worker waits for the lock before checking its published socket.
            subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), str(fd), str(path),
                 str(identity), address, str(port), inode],
                pass_fds=(fd,), start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
            )
            state.write_text(f"{identity} {endpoint}")
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def pipe(source, destination, first=b""):
    try:
        if first:
            destination.sendall(first)
        while True:
            data = source.recv(65536)
            if not data:
                break
            destination.sendall(data)
    except OSError:
        pass
    finally:
        try:
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def forward(client, address, port, inode):
    with client:
        try:
            # An empty connection probes the Unix listener without using SSH.
            client.settimeout(CLIENT_TIMEOUT)
            first = client.recv(65536)
            if not first or listener_inode(address, port) != inode:
                return
            client.settimeout(None)
            with socket.create_connection((address, port), timeout=CLIENT_TIMEOUT) as upstream:
                upstream.settimeout(None)
                outgoing = Thread(target=pipe, args=(client, upstream, first), daemon=True)
                outgoing.start()
                pipe(upstream, client)
                outgoing.join()
        except (OSError, RuntimeError):
            pass


def owns_socket(path, identity):
    try:
        return path.stat().st_ino == identity
    except FileNotFoundError:
        return False


def serve(fd, path, identity, address, port, inode):
    directory = path.parent
    slots = BoundedSemaphore(MAX_CONNECTIONS)

    def serve_client(client):
        try:
            forward(client, address, port, inode)
        finally:
            slots.release()

    with socket.socket(fileno=fd) as relay:
        try:
            with lock(directory):
                if not owns_socket(path, identity):
                    return
            relay.settimeout(2)
            while owns_socket(path, identity) and listener_inode(address, port) == inode:
                try:
                    client, _ = relay.accept()
                except socket.timeout:
                    continue
                if not slots.acquire(blocking=False):
                    client.close()
                    continue
                try:
                    Thread(target=serve_client, args=(client,), daemon=True).start()
                except RuntimeError:
                    client.close()
                    slots.release()
        finally:
            with lock(directory):
                if owns_socket(path, identity):
                    stop(directory)


if __name__ == "__main__":
    fd, path, identity, address, port, inode = sys.argv[1:]
    # The launcher exits so make can finish after handing off the listener.
    if os.fork() == 0:
        serve(int(fd), Path(path), int(identity), address, int(port), inode)
