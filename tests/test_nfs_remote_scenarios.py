"""Real NFS acceptance scenarios against externally provisioned VMs.

The environment is declared by a VM environment manifest (see
``scripts/testenv/vmenv.py`` and ``docs/test-environments.md``). The class
skips as a whole when no environment is declared; the strict ``test-nfs``
suite already fails earlier in that case, so these skips never downgrade
required acceptance. Synthetic tests stay in their own suites and are
excluded from real acceptance counts by the runner.

All mdma invocations use an EXPLICIT ``kind = "nfs"`` profile: the local
backend rejects NFS filesystems, and only the NFS target verifies the
genuine mount route against the server-side archive.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
import uuid
from types import SimpleNamespace

SCRIPTS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"
)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import nfs_scenarios  # noqa: E402

from tests import remote_nfs_fixture  # noqa: E402
from tests.helpers import BaseCase  # noqa: E402

NFS_PROFILE_TEMPLATE = """version = 1

[profiles.nfs.target]
kind = "nfs"
root = "{mount}"
host = "{server_host}"
export = "{export}"
server_root = "{server_root}"

[profiles.nfs.transfer]
timeout_seconds = 60.0
"""

SOFT_PROFILE_TEMPLATE = """version = 1

[profiles.nfs.target]
kind = "nfs"
root = "{soft_mount}"
host = "{server_host}"
export = "{export}"
server_root = "{server_root}"

[profiles.nfs.transfer]
timeout_seconds = 60.0
"""


class _RemoteNfsUnavailable(unittest.SkipTest):
    pass


class RemoteNfsScenarioCase(BaseCase):
    environment = None
    nfs = None
    home = ""
    config_path = ""
    wrong_config_path = ""
    soft_config_path = ""

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.nfs = remote_nfs_fixture.RemoteNfsEnvironment.from_manifest(
                os.environ.get("MDMA_NFS_ENVIRONMENT", "")
            )
            cls.identity = cls.nfs.verify_genuine_mount()
        except remote_nfs_fixture.RemoteNfsUnavailable as exc:
            raise _RemoteNfsUnavailable(str(exc)) from exc
        cls.environment = cls.nfs.environment
        home = cls.nfs.run_on_client('printf %s "$HOME"')
        cls.home = home.stdout.strip() or "/home/mdmatest"
        cls.config_path = f"{cls.home}/mdma-nfs-acceptance.toml"
        cls.wrong_config_path = f"{cls.home}/mdma-nfs-wrong-mapping.toml"
        cls.soft_config_path = f"{cls.home}/mdma-nfs-soft-mount.toml"

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.nfs is not None and cls.home:
            cls.nfs.run_on_client(
                f"rm -f {cls.config_path} {cls.wrong_config_path} {cls.soft_config_path}"
            )
        cls.nfs = None
        cls.environment = None

    def setUp(self) -> None:
        super().setUp()
        self.token = uuid.uuid4().hex
        self._write_configs()

    # -- helpers -----------------------------------------------------------

    def _write_configs(self) -> None:
        client = self.environment.client
        server = self.environment.server
        server_host = server.nfs_host or server.host
        self._write_guest_config(
            self.config_path,
            NFS_PROFILE_TEMPLATE.format(
                mount=client.mount,
                server_host=server_host,
                export=f"{server_host}:{server.archive}",
                server_root=server.archive,
            ),
        )
        self._write_guest_config(
            self.wrong_config_path,
            NFS_PROFILE_TEMPLATE.format(
                mount=client.mount,
                server_host=server_host,
                export=f"{server_host}:{server.archive}",
                server_root=f"{server.archive}/definitely-not-the-mount-root",
            ),
        )
        self._write_guest_config(
            self.soft_config_path,
            SOFT_PROFILE_TEMPLATE.format(
                soft_mount=f"{client.mount}-soft",
                server_host=server_host,
                export=f"{server_host}:{server.archive}",
                server_root=server.archive,
            ),
        )

    def _write_guest_config(self, path: str, content: str) -> None:
        quoted = path.replace("'", "'\\''")
        result = self.nfs.run_on_client(f"cat > '{quoted}' <<'MDMAEOF'\n{content}MDMAEOF")
        self.assertEqual(result.returncode, 0, result.stderr)

    def _mdma(self, *args: str, config: str | None = None):
        return self.nfs.run_mdma(
            *args,
            "--profile",
            "nfs",
            "--config",
            config or self.config_path,
            "--json",
        )

    def _probe(self, wrong_mapping: bool = False):
        """mdma target probe used by the outage/mapping scenarios."""
        return self._mdma(
            "doctor",
            config=self.wrong_config_path if wrong_mapping else self.config_path,
        )

    def _media_relative_paths(self) -> set[str]:
        """Relative media paths as seen through the CLIENT mount."""
        mount = self.environment.client.mount
        result = self.nfs.run_on_client(
            f"find '{mount}' -type f -not -path '*/.mdma/*' -printf '%P\\n' 2>/dev/null | sort"
        )
        return {line for line in result.stdout.splitlines() if line}

    def _newly_landed_relative_path(self, before: set[str]) -> str:
        """The ONE media file this import added, determined by a diff.

        The naming scheme adds timestamps, so the original source name is
        not the landed name; the actual saved relative path is determined
        through the client's view and then mapped onto the server archive.
        """
        new = sorted(self._media_relative_paths() - before)
        self.assertEqual(len(new), 1, f"expected exactly one new media file, got {new}")
        return new[0]

    def _server_path_for(self, relative: str) -> str:
        return f"{self.environment.server.archive.rstrip('/')}/{relative}"

    # -- scenarios ---------------------------------------------------------

    def test_client_uses_a_genuine_hard_nfs_mount(self) -> None:
        self.assertTrue(self.identity["fstype"].startswith("nfs"))
        self.assertIn("hard", self.identity["options"])
        archive_leaf = self.environment.server.archive.rstrip("/").split("/")[-1]
        self.assertIn(archive_leaf, self.identity["source"])

    def test_shared_import_index_verify_eligible_flow(self) -> None:
        source = f"{self.home}/nfs-source-fixture-{self.token}"
        media = f"{source}/DCIM/DSC0001-{self.token}.ARW"
        self.nfs.run_on_client(f"mkdir -p '{source}/DCIM'")
        self.nfs.run_on_client(f"printf photo-bytes-{self.token} > '{media}'")

        imported = self._mdma("import", source)
        self.assertEqual(imported.returncode, 0, imported.stderr)
        result = json.loads(imported.stdout)
        self.assertEqual(result["status"], "completed")
        job_id = result["job_id"]

        resumed = self.nfs.run_mdma("resume", job_id, "--json")
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(json.loads(resumed.stdout)["status"], "completed")

        indexed = self._mdma("index-target")
        self.assertEqual(indexed.returncode, 0, indexed.stderr)
        self.assertEqual(json.loads(indexed.stdout)["schema"], "mdma.archive-index")

        verified = self._mdma("verify", job_id)
        self.assertEqual(verified.returncode, 0, verified.stderr)

        eligible = self._mdma("eligible", source)
        self.assertEqual(eligible.returncode, 0, eligible.stderr)
        self.assertTrue(json.loads(eligible.stdout)["whole_card_covered"])

    def test_missing_mount_withholds_confirmation(self) -> None:
        result = nfs_scenarios.missing_mount_scenario(self.environment, self._probe)
        self.assertEqual(result["status"], "passed", result["detail"])

    def test_wrong_route_mapping_is_rejected(self) -> None:
        result = nfs_scenarios.wrong_mapping_scenario(self.environment, self._probe)
        self.assertEqual(result["status"], "passed", result["detail"])

    def test_soft_mount_is_not_accepted(self) -> None:
        def soft_probe(soft_mount: str):
            self.assertEqual(soft_mount, f"{self.environment.client.mount}-soft")
            return self._mdma("doctor", config=self.soft_config_path)

        result = nfs_scenarios.soft_mount_rejected_scenario(
            self.environment, soft_probe
        )
        self.assertEqual(result["status"], "passed", result["detail"])

    def test_same_size_server_corruption_is_detected(self) -> None:
        source = f"{self.home}/corruption-source-{self.token}"
        self.nfs.run_on_client(f"mkdir -p '{source}/DCIM'")
        payload = f"corruptible-{self.token}"
        self.nfs.run_on_client(f"printf {payload} > '{source}/DCIM/BIG-{self.token}.ARW'")
        before = self._media_relative_paths()
        imported = self._mdma("import", source)
        self.assertEqual(imported.returncode, 0, imported.stderr)
        job_id = json.loads(imported.stdout)["job_id"]

        relative = self._newly_landed_relative_path(before)
        corrupted = nfs_scenarios.same_size_corruption_scenario(
            self.environment,
            self._server_path_for(relative),
            size=len(payload),
        )
        self.assertEqual(corrupted["status"], "passed", corrupted["detail"])

        verified = self._mdma("verify", job_id)
        self.assertNotEqual(
            verified.returncode, 0, "same-size corruption must fail verification"
        )

    def test_hard_mount_outage_keeps_control_responsive(self) -> None:
        server_qmp = self.environment.server.qmp_socket
        if not server_qmp:
            raise _RemoteNfsUnavailable(
                "no server QMP socket declared (set it in the VM environment "
                "manifest to run the hard-mount outage scenario)"
            )
        source = f"{self.home}/outage-source-{self.token}"
        self.nfs.run_on_client(f"mkdir -p '{source}/DCIM'")
        self.nfs.run_on_client(
            f"printf outage-media-{self.token} > '{source}/DCIM/OUT-{self.token}.ARW'"
        )
        # The worker is a REAL import with its required source argument.
        ssh_argv = nfs_scenarios._ssh_argv(
            self.environment.client,
            f"~/venv/bin/mdma import {source} --profile nfs "
            f"--config {self.config_path} --json",
        )

        def worker_command():
            process = subprocess.Popen(
                ssh_argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
            )
            holder: dict = {}

            def result():
                if "completed" not in holder:
                    out, err = process.communicate()
                    holder["completed"] = subprocess.CompletedProcess(
                        ssh_argv, process.returncode, out, err
                    )
                return holder["completed"]

            return SimpleNamespace(
                poll_fn=lambda: process.poll() is not None, result=result
            )

        def recovery_probe():
            # A fresh import after the outage proves the environment and the
            # source claims recovered; withheld confirmation is never assumed.
            return self._mdma("import", source)

        result = nfs_scenarios.hard_mount_outage_scenario(
            self.environment,
            server_qmp,
            worker_command,
            recovery_probe=recovery_probe,
        )
        self.assertEqual(result["status"], "passed", result["scenarios"])


if __name__ == "__main__":
    unittest.main()
