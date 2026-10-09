"""Real NFS acceptance scenarios against externally provisioned VMs.

The environment is declared by a VM environment manifest (see
``scripts/testenv/vmenv.py`` and ``docs/test-environments.md``). The class
skips as a whole when no environment is declared; the strict ``test-nfs``
suite already fails earlier in that case, so these skips never downgrade
required acceptance. Synthetic tests stay in their own suites and are
excluded from real acceptance counts by the runner.
"""

from __future__ import annotations

import json
import os
import unittest

from tests import remote_nfs_fixture
from tests.helpers import BaseCase


class _RemoteNfsUnavailable(unittest.SkipTest):
    pass


class RemoteNfsScenarioCase(BaseCase):
    environment = None

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.nfs = remote_nfs_fixture.RemoteNfsEnvironment.from_manifest(
                os.environ.get("MDMA_NFS_ENVIRONMENT", "")
            )
        except remote_nfs_fixture.RemoteNfsUnavailable as exc:
            raise _RemoteNfsUnavailable(str(exc)) from exc

    @classmethod
    def tearDownClass(cls) -> None:
        cls.nfs = None

    def test_client_uses_a_genuine_hard_nfs_mount(self) -> None:
        identity = self.nfs.verify_genuine_mount()
        self.assertTrue(identity["fstype"].startswith("nfs"))
        self.assertIn("hard", identity["options"])
        # The server path must be part of the mounted source route.
        self.assertIn(self.nfs.server.archive.split("/")[-1], identity["source"])

    def test_shared_import_index_verify_eligible_flow(self) -> None:
        source = os.path.join(self.nfs.client.mount, "source-fixture")
        self.nfs.run_on_client(f"mkdir -p '{source}/DCIM'")
        media = f"{source}/DCIM/DSC0001.ARW"
        self.nfs.run_on_client(f"printf photo-bytes > '{media}'")
        target = os.path.join(self.nfs.client.mount, "target")

        code, out, err = self._mdma_json(
            "import", source, "--target", target, "--json"
        )
        result = json.loads(out)
        self.assertEqual(result["status"], "completed")
        job_id = result["job_id"]

        code, out, err = self._mdma_json("index-target", "--target", target, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["schema"], "mdma.archive-index")

        code, out, err = self._mdma_json("verify", job_id, "--target", target, "--json")
        self.assertEqual(code, 0, err)

        code, out, err = self._mdma_json("eligible", source, "--target", target, "--json")
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["whole_card_covered"])

    def _mdma_json(self, *args: str):
        result = self.nfs.run_mdma(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.returncode, result.stdout, result.stderr


if __name__ == "__main__":
    unittest.main()
