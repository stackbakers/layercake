#!/usr/bin/env python3
"""Test double for the local ``ssh`` executable.

The real backend invokes ``ssh`` with argument arrays and one remote command.
This stub understands just enough of that interface to exercise the
transport plumbing without a server:

* ``run`` (default): execute the remote command through ``sh -c`` locally.
* ``garbage``: print unexpected startup text and exit 0.
* ``flood``: print more stdout than any frame limit allows.
* ``flood-stderr``: emit a large stderr stream while running the command.
* ``exit-early``: close the pipes and exit without reading stdin.
* ``slow-sink``: read stdin in small delayed chunks before answering.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time


def split_argv(argv: list[str]) -> tuple[list[str], int, str, str]:
    options: list[str] = []
    port = 22
    destination = ""
    index = 0
    while index < len(argv):
        argument = argv[index]
        if argument == "-o":
            options.append(argv[index + 1])
            index += 2
            continue
        if argument == "-p":
            port = int(argv[index + 1])
            index += 2
            continue
        if argument.startswith("-"):
            index += 1
            continue
        destination = argument
        index += 1
        break
    command = argv[index] if index < len(argv) else ""
    return options, port, destination, command


def main() -> int:
    options, _port, _destination, command = split_argv(sys.argv[1:])
    mode = os.environ.get("MDMA_SSH_STUB_MODE", "run")
    if mode == "run":
        return subprocess.run(["sh", "-c", command]).returncode
    if mode == "garbage":
        sys.stdout.write("motd noise before the frame\n")
        return 0
    if mode == "flood":
        block = b"x" * 65536
        for _ in range(2048):  # 128 MiB, beyond the default stdout limit
            os.write(1, block)
        return 0
    if mode == "flood-stderr":
        block = b"e" * 4096
        for _ in range(256):  # 1 MiB of diagnostics while the command runs
            os.write(2, block)
        return subprocess.run(["sh", "-c", command]).returncode
    if mode == "exit-early":
        sys.stdout.close()
        sys.stderr.close()
        return 0
    if mode == "slow-sink":
        total = 0
        while True:
            block = sys.stdin.buffer.read(4096)
            if not block:
                break
            total += len(block)
            time.sleep(0.001)
        sys.stdout.write(f"consumed {total} bytes\n")
        return 0
    raise SystemExit(f"unknown stub mode {mode!r}")


if __name__ == "__main__":
    raise SystemExit(main())
