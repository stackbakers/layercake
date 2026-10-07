"""Shared helpers for the mdma test suite (stdlib unittest, pytest-compatible)."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest

from mdma.cli import main


def write(path: bytes, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


class BaseCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def path(self, *parts: str) -> str:
        return os.path.join(self.root, *parts)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        buf = io.BytesIO()
        wrapper = io.TextIOWrapper(
            buf, encoding="utf-8", errors="surrogateescape", write_through=True
        )
        err = io.StringIO()
        try:
            with contextlib.redirect_stdout(wrapper), contextlib.redirect_stderr(err):
                code = main(list(args))
        except SystemExit as exc:  # argparse error paths
            code = exc.code if isinstance(exc.code, int) else 2
        wrapper.flush()
        return code, buf.getvalue().decode("utf-8", "surrogateescape"), err.getvalue()

    def make_source(self, files: dict[str, bytes]) -> str:
        src = self.path("source")
        for rel, data in files.items():
            write(os.path.join(src.encode(), rel.encode()), data)
        return src

    def write_config(self, body: str) -> str:
        cfg = self.path("config.toml")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write(body)
        return cfg

    def local_profile(self, target: str, extra: str = "") -> str:
        return (
            "version = 1\n"
            "[profiles.test.target]\n"
            'kind = "local"\n'
            f'root = "{target}"\n'
            f"{extra}"
        )
