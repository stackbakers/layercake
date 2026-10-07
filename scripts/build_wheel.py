#!/usr/bin/env python3
"""Bootstrap wheel builder for environments without ``python -m build``.

The declared toolchain is setuptools + ``build`` (see pyproject.toml). This
script exists only for offline/minimal environments: it packs ``src/mdma``
into a spec-compliant wheel (PEP 427) without third-party dependencies.
Prefer ``make build-package`` whenever the toolchain is available.
"""

from __future__ import annotations

import base64
import hashlib
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src" / "mdma"
DIST = REPO / "dist"
VERSION = "0.1.0"
NAME = "mdma"


def record_digest(data: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(
        hashlib.sha256(data).digest()
    ).rstrip(b"=").decode()


def main() -> int:
    DIST.mkdir(exist_ok=True)
    wheel_path = DIST / f"{NAME}-{VERSION}-py3-none-any.whl"
    entries: list[tuple[str, bytes]] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC.parent)
        entries.append((rel.as_posix(), path.read_bytes()))

    metadata = (
        "Metadata-Version: 2.1\n"
        f"Name: {NAME}\n"
        f"Version: {VERSION}\n"
        "Requires-Python: >=3.11\n"
        "Summary: MDMA - Manage Digital Media Assets: read-only media discovery"
        " and deterministic import planning\n"
    )
    entries.append((f"{NAME}-{VERSION}.dist-info/METADATA", metadata.encode()))
    entries.append(
        (
            f"{NAME}-{VERSION}.dist-info/WHEEL",
            b"Wheel-Version: 1.0\nGenerator: mdma-bootstrap (1.0)\n"
            b"Root-Is-Purelib: true\nTag: py3-none-any\n",
        )
    )
    entries.append(
        (
            f"{NAME}-{VERSION}.dist-info/entry_points.txt",
            b"[console_scripts]\nmdma = mdma.cli:main\n",
        )
    )

    record_lines = [f"{name},{record_digest(data)}" for name, data in entries]
    record_name = f"{NAME}-{VERSION}.dist-info/RECORD"
    record_lines.append(f"{record_name},,")
    entries.append(
        (record_name, "\n".join(record_lines).encode() + b"\n")
    )

    with zipfile.ZipFile(wheel_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            info = zipfile.ZipInfo(name)
            zf.writestr(info, data)
    print(wheel_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
