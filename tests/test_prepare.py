"""Exercise desktop setup and cleanup without a graphical session or Docker."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "prepare", Path(__file__).resolve().parents[1] / "template/.devenv/prepare.py"
)
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


@unittest.skipIf(os.getuid() == 0, "Host preparation requires a non-root user")
class DesktopPreparationTests(unittest.TestCase):
    def test_desktop_cookie_is_outside_project_and_removed_in_headless_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            legacy_desktop = project / ".local/desktop"
            legacy_desktop.mkdir(parents=True)
            legacy_cookie = legacy_desktop / "Xauthority"
            legacy_cookie.write_bytes(b"old-cookie")
            self.addCleanup(os.chdir, Path.cwd())
            self.addCleanup(os.umask, os.umask(0o077))
            os.chdir(project)

            def xauth(command, **kwargs):
                if command[1] == "nlist":
                    return subprocess.CompletedProcess(command, 0, stdout=b"0100 test-cookie\n")
                Path(command[2]).write_bytes(kwargs["input"])
                return subprocess.CompletedProcess(command, 0)

            override = project / ".local/compose.json"
            with (
                patch.dict(os.environ, {"DISPLAY": ":99", "DEVENV_SSH": "off",
                                        "DEVENV_X11": "on"}, clear=True),
                patch.object(prepare.Path, "is_socket", return_value=True),
                patch.object(prepare.subprocess, "run", side_effect=xauth),
            ):
                prepare.prepare()
                dev = json.loads(override.read_text())["services"]["dev"]
                desktop_mount = next(mount for mount in dev["volumes"]
                                     if mount["target"] == "/run/devenv-x11")
                credentials = Path(desktop_mount["source"])
                cookie = credentials / "Xauthority"
                self.addCleanup(credentials.rmdir)
                self.addCleanup(cookie.unlink, missing_ok=True)
                self.assertFalse(credentials.is_relative_to(project))
                self.assertEqual(credentials.stat().st_mode & 0o777, 0o700)
                self.assertEqual(cookie.read_bytes(), b"ffff test-cookie\n")
                self.assertFalse(legacy_cookie.exists())
                self.assertTrue(desktop_mount["read_only"])

                for mode, display in (("off", ":99"), ("auto", "")):
                    with self.subTest(mode=mode):
                        prepare.prepare()
                        self.assertTrue(cookie.is_file())
                        legacy_cookie.write_bytes(b"old-cookie")
                        with patch.dict(os.environ, {"DEVENV_X11": mode, "DISPLAY": display}):
                            prepare.prepare()
                        self.assertFalse(legacy_cookie.exists())
                        self.assertFalse(cookie.exists())
                        dev = json.loads(override.read_text())["services"]["dev"]
                        self.assertEqual(dev["volumes"], [])
                        self.assertNotIn("XAUTHORITY", dev["environment"])
