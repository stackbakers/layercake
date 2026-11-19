"""Relay an OpenSSH loopback X11 listener through a private Unix socket."""
import os
import socket
import struct
import subprocess
import sys
from pathlib import Path
from threading import Thread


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


def start(path, address, port, inode):
    if path.is_socket():
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(str(path))
                return
            except ConnectionRefusedError:
                path.unlink(missing_ok=True)

    with socket.socket(socket.AF_UNIX) as relay:
        relay.bind(str(path))
        try:
            relay.listen()
            fd = relay.fileno()
            subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), str(fd), str(path),
                 address, str(port), inode],
                pass_fds=(fd,), start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
            )
        except (OSError, subprocess.CalledProcessError):
            path.unlink(missing_ok=True)
            raise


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
            first = client.recv(65536)
            if not first or listener_inode(address, port) != inode:
                return
            with socket.create_connection((address, port), timeout=5) as upstream:
                upstream.settimeout(None)
                outgoing = Thread(target=pipe, args=(client, upstream, first), daemon=True)
                outgoing.start()
                pipe(upstream, client)
                outgoing.join()
        except OSError:
            pass


def serve(fd, path, address, port, inode):
    try:
        with socket.socket(fileno=fd) as relay:
            relay.settimeout(2)
            while listener_inode(address, port) == inode:
                try:
                    client, _ = relay.accept()
                except socket.timeout:
                    continue
                Thread(target=forward, args=(client, address, port, inode), daemon=True).start()
    finally:
        path.unlink(missing_ok=True)
        (path.parent / "Xauthority").unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    fd, path, address, port, inode = sys.argv[1:]
    # The launcher exits so make can finish after handing off the listener.
    if os.fork() == 0:
        serve(int(fd), Path(path), address, int(port), inode)
