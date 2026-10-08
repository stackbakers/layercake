"""Private camera fixture loading (task 3.5).

The loader is exercised deterministically in ``LoaderCase``; the planning
run over real private camera material skips itself with a traceable reason
until ``MDMA_PRIVATE_FIXTURES`` points at a fixture directory. These runs
verify planning over camera files with recorded provenance and are
explicitly NOT camera acceptance.
"""

from __future__ import annotations

import base64
import json
import os
import unittest

from tests.helpers import BaseCase
from tests.private_fixtures import ENV_VAR, load_private_fixtures


class LoaderCase(BaseCase):
    def test_unset_variable_gives_traceable_reason(self) -> None:
        old = os.environ.pop(ENV_VAR, None)
        try:
            paths, reason = load_private_fixtures()
        finally:
            if old is not None:
                os.environ[ENV_VAR] = old
        self.assertEqual(paths, [])
        self.assertIn(ENV_VAR, reason)
        self.assertIn("not set", reason)

    def test_missing_directory_gives_traceable_reason(self) -> None:
        old = os.environ.get(ENV_VAR)
        os.environ[ENV_VAR] = self.path("does-not-exist")
        try:
            paths, reason = load_private_fixtures()
        finally:
            if old is None:
                os.environ.pop(ENV_VAR, None)
            else:
                os.environ[ENV_VAR] = old
        self.assertEqual(paths, [])
        self.assertIn("missing directory", reason)

    def test_media_files_are_discovered(self) -> None:
        fixture_dir = self.path("private")
        os.makedirs(os.path.join(fixture_dir, "DCIM"))
        for name in ("A.ARW", "B.MP4", "notes.txt"):
            with open(os.path.join(fixture_dir, "DCIM", name), "wb") as fh:
                fh.write(b"x")
        old = os.environ.get(ENV_VAR)
        os.environ[ENV_VAR] = fixture_dir
        try:
            paths, reason = load_private_fixtures()
        finally:
            if old is None:
                os.environ.pop(ENV_VAR, None)
            else:
                os.environ[ENV_VAR] = old
        self.assertIsNone(reason)
        self.assertEqual(
            [p.name for p in paths], ["A.ARW", "B.MP4"]
        )


class PrivateFixturePlanningCase(BaseCase):
    def test_plan_over_private_camera_material(self) -> None:
        paths, reason = load_private_fixtures()
        if reason is not None:
            self.skipTest(reason)
        if not shutil_which("exiftool"):
            self.skipTest("exiftool is not installed")
        root = os.path.commonpath([str(p.parent) for p in paths])
        cfg = self.write_config(self.local_profile(self.path("target")))
        code, out, err = self.run_cli(
            "scan", root, "--profile", "test", "--config", cfg, "--json"
        )
        self.assertEqual(err, "")
        plan = json.loads(out)
        selected = [m for m in plan["mappings"] if m["role"] == "media"]
        self.assertTrue(selected, "private fixtures must yield selected media")
        for mapping in selected:
            source = base64.b64decode(mapping["source"]["b64"]).decode()
            self.assertTrue(
                any(p.name == os.path.basename(source) for p in paths),
                f"unexpected source {source}",
            )
            # Every planned media either has a recorded provenance time or an
            # explicit undated/fallback destination.
            group = next(
                (g for g in plan["groups"] if g["key"] == mapping["group"]), None
            )
            if mapping["destination"]["display"].startswith("_undated/"):
                self.assertTrue(
                    any(i["code"] == "time-unresolved" for i in plan["issues"])
                )
            else:
                self.assertIsNotNone(group["base_time"])
                self.assertTrue(group["base_time"]["tag"])


def shutil_which(name: str) -> str | None:
    import shutil

    return shutil.which(name)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
