"""Loader for private camera fixtures via ``MDMA_PRIVATE_FIXTURES``.

The environment variable points at a directory with private camera media.
Tests using it skip themselves with a traceable reason when the variable is
unset, the directory is missing or contains no media files. Camera
acceptance is never claimed from these runs; they verify that real camera
material plans end to end with recorded provenance.
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_VAR = "MDMA_PRIVATE_FIXTURES"


def load_private_fixtures() -> tuple[list[Path], str | None]:
    """Return ``(media_paths, skip_reason)``.

    ``skip_reason`` is None iff usable fixtures were found; otherwise it
    explains exactly why the private fixture run is unavailable.
    """
    raw = os.environ.get(ENV_VAR, "").strip()
    if not raw:
        return [], f"{ENV_VAR} is not set; private camera fixtures are unavailable"
    root = Path(raw)
    if not root.is_dir():
        return [], f"{ENV_VAR} points to a missing directory: {raw}"
    from mdma.registry import MEDIA_EXTENSIONS

    paths = sorted(
        path
        for path in root.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and path.suffix.lower().lstrip(".") in MEDIA_EXTENSIONS
    )
    if not paths:
        return [], f"no media files found under {ENV_VAR}={raw}"
    return paths, None
