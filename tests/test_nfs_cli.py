"""CLI-level NFS target commands driven through a stub ``ssh`` on PATH.

The real transport is replaced by a wrapper named ``ssh`` that executes
``tests/ssh_stub.py`` locally, and the mount table is supplied directly, so
the whole command path (``doctor``, ``init-target``, ``import``, ``resume``)
is exercised without a privileged NFS mount or an sshd.
"""

from __future__ import annotations

import json
import os
import re
import unittest
from unittest.mock import patch

from mdma.nfs_worker import force_stop, wait_for_exit
from mdma.source_claim import SourceBusyError, claim_source
from mdma.targets import TargetError
from tests.helpers import BaseCase, write
from tests.test_nfs_target import synthetic_mount

STUB = os.path.join(os.path.dirname(__file__), "ssh_stub.py")


class NfsCliCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.target_root = self.path("target-root")
        os.makedirs(self.target_root)
        self.source = self.make_source({"DCIM/100MSDCF/A.JPG": b"photo-bytes"})
        self.runtime = self.path("runtime")
        os.makedirs(self.runtime, mode=0o700)
        self.state_home = self.path("state-home")
        self.bin = self.path("bin")
        os.makedirs(self.bin)
        wrapper = os.path.join(self.bin, "ssh")
        write(
            wrapper.encode(),
            ("#!/bin/sh\nexec python3 " + STUB + ' "$@"\n').encode(),
        )
        os.chmod(wrapper, 0o755)
        self.environment = {
            "PATH": self.bin + os.pathsep + os.environ["PATH"],
            "XDG_STATE_HOME": self.state_home,
            "XDG_RUNTIME_DIR": self.runtime,
            "MDMA_SSH_STUB_MODE": "run",
        }
        self.config = self.write_config(
            "version = 1\n"
            "[profiles.nfs.target]\n"
            'kind = "nfs"\n'
            f'root = "{self.target_root}"\n'
            'host = "stub-host"\n'
            f'server_root = "{self.target_root}"\n'
            'export = "srv:/export"\n'
            "\n[profiles.nfs.transfer]\n"
            "timeout_seconds = 10.0\n"
        )
        self.reader = synthetic_mount(self.target_root)

    def _run(self, *args: str):
        with patch.dict(os.environ, self.environment), patch(
            "mdma.nfs_target.read_mountinfo", self.reader
        ):
            return self.run_cli(*args)

    def _run_with(self, extra_env: dict, *args: str):
        environment = dict(self.environment)
        environment.update(extra_env)
        with patch.dict(os.environ, environment), patch(
            "mdma.nfs_target.read_mountinfo", self.reader
        ):
            return self.run_cli(*args)

    def test_doctor_then_init_target_report_the_nfs_target(self) -> None:
        code, out, err = self._run(
            "doctor", "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertFalse(payload["initialized"])
        self.assertEqual(payload["root"], self.target_root)

        code, out, err = self._run(
            "init-target", "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["initialized"])
        self.assertTrue(payload["target_uuid"])

        code, out, err = self._run(
            "doctor", "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["initialized"])

    def test_import_resume_and_verify_through_the_composite_backend(self) -> None:
        code, out, err = self._run(
            "init-target", "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        code, out, err = self._run(
            "import", self.source, "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(err, "")
        result = json.loads(out)
        self.assertEqual(result["schema"], "mdma.import-result")
        self.assertEqual(result["status"], "completed")
        self.assertIn(code, (0, 4))
        job_id = result["job_id"]

        landed = []
        for directory, _subdirs, names in os.walk(self.target_root):
            for name in names:
                path = os.path.join(directory, name)
                with open(path, "rb") as stream:
                    if stream.read() == b"photo-bytes":
                        landed.append(os.path.relpath(path, self.target_root))
        self.assertEqual(len(landed), 1)
        self.assertFalse(landed[0].startswith(".mdma"))

        code, out, err = self._run("resume", job_id, "--json")
        self.assertEqual(err, "")
        self.assertEqual(json.loads(out)["status"], "completed")

        code, out, err = self._run(
            "index-target", "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["schema"], "mdma.archive-index")

        code, out, err = self._run(
            "verify", job_id, "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["schema"], "mdma.verify-result")

        code, out, err = self._run(
            "eligible", self.source, "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        eligibility = json.loads(out)
        self.assertEqual(eligibility["schema"], "mdma.eligibility-result")
        self.assertTrue(eligibility["whole_card_covered"])

    def test_route_challenge_runs_on_mutation_but_not_diagnosis(self) -> None:
        from mdma.nfs_target import NfsTargetBackend

        # ``doctor`` is read-only and must not run the mutating challenge.
        with patch.object(
            NfsTargetBackend, "challenge_routes", side_effect=TargetError("no probe")
        ):
            code, out, err = self._run(
                "doctor", "--profile", "nfs", "--config", self.config, "--json"
            )
        self.assertEqual(code, 0, err)

        code, _out, err = self._run(
            "init-target", "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)

        with patch.object(
            NfsTargetBackend,
            "challenge_routes",
            side_effect=TargetError("route challenge failed"),
        ):
            code, _out, err = self._run(
                "import", self.source, "--profile", "nfs", "--config", self.config, "--json"
            )
        self.assertEqual(code, 2)
        self.assertIn("route challenge failed", err)
        landed = [
            name
            for _dir, _subdirs, names in os.walk(self.target_root)
            for name in names
            if not _dir.startswith(os.path.join(self.target_root, ".mdma"))
        ]
        self.assertEqual(landed, [])

    def test_pending_worker_keeps_the_source_claim(self) -> None:
        code, _out, err = self._run(
            "init-target", "--profile", "nfs", "--config", self.config, "--json"
        )
        self.assertEqual(code, 0, err)
        code, _out, err = self._run_with(
            {"MDMA_NFS_WORKER_STALL": "5", "MDMA_NFS_WORKER_LIVENESS": "0.3"},
            "import",
            self.source,
            "--profile",
            "nfs",
            "--config",
            self.config,
            "--json",
        )
        self.assertEqual(code, 3)
        self.assertIn("cancellation pending", err)
        match = re.search(r"pid (\d+)", err)
        self.assertIsNotNone(match, err)
        pid = int(match.group(1))
        try:
            with patch.dict(os.environ, self.environment):
                # The worker still holds the inherited claim, so a second mdma
                # process must not be able to take the medium.
                with self.assertRaises(SourceBusyError):
                    claim_source(os.fsencode(self.source)).acquire()
        finally:
            force_stop(pid)
            self.assertTrue(wait_for_exit(pid, 3.0))
        with patch.dict(os.environ, self.environment):
            claim_source(os.fsencode(self.source)).acquire().release()

    def test_eligible_pending_worker_keeps_the_source_claim(self) -> None:
        code, _out, err = self._run_with(
            {"MDMA_NFS_WORKER_STALL": "5", "MDMA_NFS_WORKER_LIVENESS": "0.3"},
            "eligible",
            self.source,
            "--profile",
            "nfs",
            "--config",
            self.config,
            "--json",
        )
        self.assertEqual(code, 3)
        self.assertIn("cancellation pending", err)
        match = re.search(r"pid (\d+)", err)
        self.assertIsNotNone(match, err)
        pid = int(match.group(1))
        try:
            with patch.dict(os.environ, self.environment):
                # Even the read-only audit must not release the inherited lock
                # while the supervised worker may still hold the medium.
                with self.assertRaises(SourceBusyError):
                    claim_source(os.fsencode(self.source)).acquire()
        finally:
            force_stop(pid)
            self.assertTrue(wait_for_exit(pid, 3.0))
        with patch.dict(os.environ, self.environment):
            claim_source(os.fsencode(self.source)).acquire().release()


if __name__ == "__main__":
    unittest.main()
