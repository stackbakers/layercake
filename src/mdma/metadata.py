"""Bounded, read-only ExifTool integration.

ExifTool is invoked as an argument array with JSON output and no shell.
Batches are bounded by ``transfer.batch_files`` and each invocation has an
explicit timeout. Failures (missing executable, malformed output, timeout,
per-file parse errors) are recorded and never silently exclude a file with a
known media extension: the extension registry provides the fallback
classification.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

CHUNK_SIZE = 1024 * 1024

REQUESTED_TAGS = (
    "-DateTimeOriginal",
    "-CreateDate",
    "-MediaCreateDate",
    "-CreationDate",
    "-SubSecTimeOriginal",
    "-SubSecCreateDate",
    "-OffsetTimeOriginal",
    "-OffsetTime",
    "-TimeZoneOffset",
    "-Make",
    "-Model",
    "-FileType",
    "-MIMEType",
)


@dataclass
class FileMetadata:
    tags: dict[str, str]
    error: str | None = None


def find_exiftool() -> str | None:
    return shutil.which("exiftool")


class BatchError(Exception):
    """A whole ExifTool batch failed; every file in it is marked."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def probe_files(
    exiftool: str,
    files: list[bytes],
    batch_files: int,
    timeout_seconds: float,
) -> dict[bytes, FileMetadata]:
    """Run read-only ExifTool batches; return per-file tag maps or errors.

    Absolute and relative path bytes are passed through an ``-@`` argument
    file so no shell is involved and arbitrary filenames stay intact.
    """
    results: dict[bytes, FileMetadata] = {}
    for start in range(0, len(files), max(1, batch_files)):
        batch = files[start : start + max(1, batch_files)]
        results.update(_probe_batch(exiftool, batch, timeout_seconds))
    return results


def _probe_batch(
    exiftool: str, batch: list[bytes], timeout_seconds: float
) -> dict[bytes, FileMetadata]:
    with tempfile.NamedTemporaryFile(mode="wb", suffix="-mdma-args", delete=False) as argfile:
        argfile.write(b"\n".join(batch))
        argfile_path = argfile.name
    try:
        cmd = [
            exiftool,
            "-json",
            "-api",
            "largefilesupport=1",
            *REQUESTED_TAGS,
            "-@",
            argfile_path,
        ]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            raise BatchError(
                f"exiftool timed out after {timeout_seconds:g}s for a batch of {len(batch)} file(s)"
            ) from None
    finally:
        os.unlink(argfile_path)

    if proc.returncode != 0 and not proc.stdout.strip():
        raise BatchError(
            f"exiftool failed (exit {proc.returncode}): "
            f"{proc.stderr.decode('utf-8', 'replace').strip()[:400]}"
        )
    try:
        text = proc.stdout.decode("utf-8", "surrogateescape")
        payload = json.loads(text)
        if not isinstance(payload, list):
            raise ValueError("expected a JSON array")
    except (UnicodeDecodeError, ValueError) as exc:
        raise BatchError(f"malformed exiftool output: {exc}") from exc

    by_source: dict[str, dict] = {}
    for item in payload:
        if isinstance(item, dict) and "SourceFile" in item:
            by_source[item["SourceFile"]] = item

    out: dict[bytes, FileMetadata] = {}
    for path in batch:
        display = path.decode("utf-8", "surrogateescape")
        item = by_source.get(display)
        if item is None:
            out[path] = FileMetadata(tags={}, error="no exiftool result for file")
            continue
        item.pop("SourceFile", None)
        if "Error" in item:
            out[path] = FileMetadata(
                tags={}, error=f"exiftool: {item.pop('Error')}"
            )
            continue
        out[path] = FileMetadata(
            tags={k: v for k, v in item.items() if isinstance(v, (str, int, float))}
        )
    return out


def hash_file(path: bytes) -> str:
    """Stream a file through SHA-256 without buffering it whole."""
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY)
    try:
        while True:
            chunk = os.read(fd, CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    finally:
        os.close(fd)
    return h.hexdigest()
