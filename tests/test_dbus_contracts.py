"""Run the UDisks wire contract on an isolated bus, never the host bus."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from tests.helpers import BaseCase


class UDisksDBusCase(BaseCase):
    def test_private_udisks_wire_contract(self):
        repo = Path(__file__).resolve().parents[1]
        python = os.environ.get("MDMA_DESKTOP_PYTHON", str(repo / ".venv-desktop/bin/python"))
        if not os.path.exists(python) or not shutil.which("dbus-run-session"):
            self.skipTest("private D-Bus acceptance requires desktop Python and dbus-run-session")
        probe = subprocess.run([python, "-c", "import gi"], capture_output=True, check=False)
        if probe.returncode:
            self.skipTest("desktop interpreter has no PyGObject")
        env = dict(os.environ, PYTHONPATH=str(repo / "src") + os.pathsep + str(repo))
        env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        env.pop("DBUS_SYSTEM_BUS_ADDRESS", None)
        result = subprocess.run(
            ["dbus-run-session", "--", python, "-m", "tests.udisks_dbus_fixture"],
            capture_output=True,
            text=True,
            env=env,
            cwd=repo,
            timeout=45,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["private_bus"])
        self.assertEqual(len(report["passed"]), 6)
