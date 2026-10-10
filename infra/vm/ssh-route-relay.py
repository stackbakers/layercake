#!/usr/bin/env python3
"""Run-scoped TCP relay for the guest's actual mdma-to-NFS-server SSH path."""

from __future__ import annotations

import argparse
import os
import select
import signal
import socket
import threading
import time


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen-port", type=int, required=True)
    parser.add_argument("--target-host", required=True)
    parser.add_argument("--target-port", type=int, default=22)
    parser.add_argument("--cut-file", required=True)
    parser.add_argument("--event-file", required=True)
    parser.add_argument("--cut-delay", type=float, default=2.0)
    args = parser.parse_args()
    stopped = threading.Event()
    cut_lock = threading.Lock()
    cut_claimed = False
    sequence = 0

    def log(message: str) -> None:
        with open(args.event_file, "a", encoding="ascii") as stream:
            stream.write(message + "\n")

    def stop(_signum, _frame) -> None:
        stopped.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", args.listen_port))
    listener.listen(16)
    listener.settimeout(0.2)
    log("LISTEN")

    def relay(client: socket.socket, upstream: socket.socket, ident: int) -> None:
        nonlocal cut_claimed
        sockets = (client, upstream)
        up_bytes = down_bytes = 0
        try:
            while not stopped.is_set():
                with cut_lock:
                    should_cut = os.path.exists(args.cut_file) and not cut_claimed
                    if should_cut:
                        cut_claimed = True
                if should_cut:
                    log(f"CUT-ARMED {ident} {up_bytes} {down_bytes}")
                    time.sleep(args.cut_delay)
                    log(f"CUT {ident} {up_bytes} {down_bytes}")
                    try:
                        os.unlink(args.cut_file)
                    except FileNotFoundError:
                        pass
                    return
                readable, _, _ = select.select(sockets, [], [], 0.1)
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    destination = upstream if source is client else client
                    destination.sendall(data)
                    if source is client:
                        up_bytes += len(data)
                    else:
                        down_bytes += len(data)
        except (OSError, ValueError):
            pass
        finally:
            for current in sockets:
                try:
                    current.close()
                except OSError:
                    pass
            log(f"CLOSE {ident} {up_bytes} {down_bytes}")

    while not stopped.is_set():
        try:
            client, _address = listener.accept()
        except TimeoutError:
            continue
        except OSError:
            break
        sequence += 1
        ident = sequence
        log(f"ACCEPT {ident}")
        try:
            upstream = socket.create_connection(
                (args.target_host, args.target_port), timeout=5
            )
        except OSError:
            client.close()
            log(f"UPSTREAM-ERROR {ident}")
            continue
        threading.Thread(target=relay, args=(client, upstream, ident), daemon=True).start()

    listener.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
