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
import shlex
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
from testenv import report as evidence_report  # noqa: E402

from tests import (  # noqa: E402
    remote_nfs_fixture,  # noqa: E402
)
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
        fingerprint = cls.nfs.run_on_client(
            "~/venv/bin/python -c 'import hashlib,pathlib,mdma; "
            "p=pathlib.Path(mdma.__file__).parent; h=hashlib.sha256(); "
            "[(h.update(x.relative_to(p).as_posix().encode()),h.update(x.read_bytes())) "
            "for x in sorted(p.rglob(\"*.py\"))]; print(h.hexdigest())'"
        )
        if fingerprint.returncode != 0 or not fingerprint.stdout.strip():
            raise _RemoteNfsUnavailable("cannot fingerprint the installed guest mdma source")
        cls.guest_code_sha256 = fingerprint.stdout.strip().splitlines()[-1]
        evidence_report.record_evidence(
            "nfs-mount-identity", "nfs.mount-identity",
            {"mount": cls.nfs.client.mount, "identity": cls.identity,
             "guest_code_sha256": cls.guest_code_sha256},
        )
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
        self.assertEqual(imported.returncode, 0, imported.stdout + imported.stderr)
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
        self.assertEqual(imported.returncode, 0, imported.stdout + imported.stderr)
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

        worker_paths = {
            name: f"/tmp/mdma-nfs-outage-{self.token}.{name}"
            for name in ("pid", "status", "log")
        }

        def worker_command():
            invocation = (
                f"~/venv/bin/mdma import {shlex.quote(source)} --profile nfs "
                f"--config {shlex.quote(self.config_path)} --json"
            )
            body = (
                f"{invocation}; rc=$?; printf '%s\\n' \"$rc\" > "
                f"{shlex.quote(worker_paths['status'])}; "
                "exit \"$rc\""
            )
            started = self.nfs.run_on_client(
                f"rm -f {shlex.quote(worker_paths['status'])}; "
                f"nohup sh -c {shlex.quote(body)} </dev/null >"
                f"{shlex.quote(worker_paths['log'])} 2>&1 & "
                f"echo $! > {shlex.quote(worker_paths['pid'])}; "
                f"cat {shlex.quote(worker_paths['pid'])}"
            )
            self.assertEqual(started.returncode, 0, started.stderr)
            pid = started.stdout.strip().splitlines()[-1]
            holder = {}

            def poll():
                alive = self.nfs.run_on_client(
                    f"kill -0 {shlex.quote(pid)} 2>/dev/null"
                )
                return alive.returncode != 0

            def result():
                if "completed" not in holder:
                    record = self.nfs.run_on_client(
                        f"cat {shlex.quote(worker_paths['status'])} 2>/dev/null; "
                        f"cat {shlex.quote(worker_paths['log'])} 2>/dev/null"
                    )
                    lines = record.stdout.splitlines()
                    rc = int(lines[0]) if lines and lines[0].isdigit() else 1
                    output = "\n".join(lines[1:])
                    holder["completed"] = subprocess.CompletedProcess(
                        ssh_argv, rc, output, record.stderr
                    )
                return holder["completed"]

            def observe_nfs_wait():
                code = (
                    "import subprocess,sys; root=int(sys.argv[1]); rows=[]; "
                    "out=subprocess.check_output(['ps','-e','-o',"
                    "'pid=,ppid=,stat=,wchan:32=,comm='],text=True); "
                    "items={}; "
                    "[(items.setdefault(int(x[1]),[]).append(int(x[0])),None) "
                    "for line in out.splitlines() "
                    "if len(x:=line.split(None,4))==5]; "
                    "todo=[root]; seen=set(); "
                    "exec('while todo:\\n p=todo.pop()\\n if p in seen: continue\\n "
                    "seen.add(p)\\n todo.extend(items.get(p,[]))\\n'); "
                    "matches=[line for line in out.splitlines() "
                    "if len(line.split(None,4))==5 "
                    "and int(line.split(None,4)[0]) in seen "
                    "and line.split(None,4)[2].startswith('D') "
                    "and any(t in line.split(None,4)[3].lower() "
                    "for t in ('nfs','rpc'))]; "
                    "print('\\n'.join(matches))"
                )
                observed = self.nfs.run_on_client(
                    f"python3 -c {shlex.quote(code)} {shlex.quote(pid)}"
                )
                detail = observed.stdout.strip() or (
                    "no descendant was observed in an NFS/RPC kernel wait"
                )
                return {
                    "blocked": observed.returncode == 0 and bool(observed.stdout.strip()),
                    "detail": detail,
                }

            worker = SimpleNamespace(poll_fn=poll, result=result)
            worker.pid = pid
            worker.observe_nfs_wait = observe_nfs_wait
            return worker

        worker_handle = {}

        def launch_worker():
            worker_handle["worker"] = worker_command()
            return worker_handle["worker"]

        def source_claim_probe():
            second = self._mdma("import", source)
            detail = ((second.stdout or "") + (second.stderr or "")).strip()
            return {"held": second.returncode != 0 and "claim" in detail.lower(), "detail": detail}

        def recovery_probe():
            worker = worker_handle["worker"]
            completed = worker.result()
            try:
                job_id = json.loads(completed.stdout)["job_id"]
            except (ValueError, KeyError):
                return subprocess.CompletedProcess([], 1, "", "resumed worker returned no job id")
            verified = self._mdma("verify", job_id)
            if verified.returncode != 0:
                return verified
            eligible = self._mdma("eligible", source)
            return eligible

        result = nfs_scenarios.hard_mount_outage_scenario(
            self.environment,
            server_qmp,
            launch_worker,
            recovery_probe=recovery_probe,
            worker_observation=lambda: worker_handle["worker"].observe_nfs_wait(),
            source_claim_probe=source_claim_probe,
        )
        self.assertEqual(result["status"], "passed", result["scenarios"])
        scenario_map = {item["id"]: item for item in result["scenarios"]}
        evidence_report.record_evidence(
            "nfs-hard-outage", "nfs.hard-outage",
            {
                "worker_wait": scenario_map[
                    "nfs.hard-mount-outage:blocked-during-outage"
                ]["detail"],
                "source_claim": scenario_map[
                    "nfs.hard-mount-outage:source-claim-retained"
                ]["status"],
                "worker_exit": scenario_map["nfs.hard-mount-outage:worker-exit"]["detail"],
                "verify_exit": scenario_map["nfs.hard-mount-outage:recovery"]["status"],
                "guest_code_sha256": self.guest_code_sha256,
                "cleanup": "server resumed; worker exited; controller stayed responsive",
            },
        )

    def test_mount_replacement_is_rejected_and_restored(self) -> None:
        result = nfs_scenarios.replaced_mount_scenario(self.environment, self._probe)
        self.assertEqual(result["status"], "passed", result["detail"])
        evidence_report.record_evidence(
            "nfs-mount-replaced", "nfs.mount-replaced", result["evidence"]
        )

    def test_server_ssh_loss_does_not_break_nfs_import_and_verification(self) -> None:
        """Cut mdma's actual guest-to-server SSH route while NFS stays live."""
        source = f"{self.home}/ssh-loss-source-{self.token}"
        self.nfs.run_on_client(f"mkdir -p '{source}/DCIM'")
        filename = f"SSHLOSS-{self.token}.ARW"
        self.nfs.run_on_client(
            f"dd if=/dev/zero of='{source}/DCIM/{filename}' bs=1M count=64 status=none"
        )
        before = self._media_relative_paths()
        self.addCleanup(self.nfs.run_on_client, f"rm -rf {shlex.quote(source)}")
        server_ip = self.environment.server.nfs_host or self.environment.server.host
        route_port = 29000 + (int(self.token[:6], 16) % 10000)
        root = f"{self.home}/nfs-ssh-route-{self.token}"
        worker_paths = {name: f"{root}.{name}" for name in ("pid", "status", "log")}
        relay_paths = {
            name: f"{root}.relay.{name}" for name in ("pid", "events", "cut")
        }
        relay_script = f"{root}.relay.py"
        route_config = f"{root}.toml"
        known_hosts_entry = f"[127.0.0.1]:{route_port}"
        public_path = os.path.join(
            os.path.dirname(self.environment.server.known_hosts),
            "ssh_host_ed25519_key.pub",
        )
        with open(public_path, encoding="ascii") as stream:
            host_key = stream.read().strip()
        known_hosts_entry += " " + host_key
        quoted_known_hosts_entry = shlex.quote(known_hosts_entry)
        pinned = self.nfs.run_on_client(
            f"if grep -Fqx -- {quoted_known_hosts_entry} ~/.ssh/known_hosts; then exit 42; fi; "
            f"printf '%s\\n' {quoted_known_hosts_entry} >> ~/.ssh/known_hosts; "
            "chmod 600 ~/.ssh/known_hosts"
        )
        self.assertEqual(pinned.returncode, 0, "could not add unique pinned relay host key")
        self.addCleanup(
            self.nfs.run_on_client,
            "python3 -c 'import pathlib,sys; p=pathlib.Path(sys.argv[1]); "
            "line=sys.argv[2]; text=p.read_text(); "
            "p.write_text(\"\".join(x for x in text.splitlines(keepends=True) "
            "if x.rstrip(\"\\n\") != line))' ~/.ssh/known_hosts "
            + quoted_known_hosts_entry,
        )
        workspace = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        relay_source_path = os.path.join(workspace, "infra", "vm", "ssh-route-relay.py")
        with open(relay_source_path, encoding="utf-8") as stream:
            relay_source = stream.read()
        copied = self._write_guest_config(relay_script, relay_source)
        self.assertIsNone(copied)
        route_config_text = NFS_PROFILE_TEMPLATE.format(
            mount=self.environment.client.mount,
            server_host="127.0.0.1",
            export=f"{server_ip}:{self.environment.server.archive}",
            server_root=self.environment.server.archive,
        ).replace('server_root = "', f'port = {route_port}\nserver_root = "')
        self._write_guest_config(route_config, route_config_text)
        relay_start = self.nfs.run_on_client(
            f"rm -f {shlex.quote(relay_paths['events'])} {shlex.quote(relay_paths['cut'])}; "
            f"nohup python3 {shlex.quote(relay_script)} --listen-port {route_port} "
            f"--target-host {shlex.quote(server_ip)} --target-port 22 "
            f"--cut-file {shlex.quote(relay_paths['cut'])} "
            f"--event-file {shlex.quote(relay_paths['events'])} --cut-delay 3 "
            f"</dev/null >/dev/null 2>&1 & echo $! > {shlex.quote(relay_paths['pid'])}; "
            f"cat {shlex.quote(relay_paths['pid'])}"
        )
        self.assertEqual(relay_start.returncode, 0, relay_start.stderr)
        relay_pid = relay_start.stdout.strip().splitlines()[-1]
        self.addCleanup(
            self.nfs.run_on_client,
            f"kill -TERM {shlex.quote(relay_pid)} 2>/dev/null || true",
        )
        self.addCleanup(
            self.nfs.run_on_client,
            "rm -f " + " ".join(
                shlex.quote(path)
                for path in (
                    *relay_paths.values(), relay_script, route_config, *worker_paths.values()
                )
            ),
        )
        relay_ready = False
        for _ in range(50):
            events = self.nfs.run_on_client(
                f"cat {shlex.quote(relay_paths['events'])} 2>/dev/null"
            ).stdout
            if "LISTEN" in events:
                relay_ready = True
                break
            import time
            time.sleep(0.1)
        self.assertTrue(relay_ready, "guest-local SSH relay did not become ready")
        invocation = (
            f"~/venv/bin/mdma import {shlex.quote(source)} --profile nfs "
            f"--config {shlex.quote(route_config)} --json"
        )
        worker_body = (
            f"{invocation}; rc=$?; echo $rc > {shlex.quote(worker_paths['status'])}; "
            "exit $rc"
        )
        launch = self.nfs.run_on_client(
            f"mkdir -p {shlex.quote(os.path.dirname(root))}; "
            f"rm -f {shlex.quote(worker_paths['status'])}; "
            f"nohup sh -c {shlex.quote(worker_body)} "
            f"</dev/null >{shlex.quote(worker_paths['log'])} 2>&1 & "
            f"echo $! > {shlex.quote(worker_paths['pid'])}; cat {shlex.quote(worker_paths['pid'])}"
        )
        self.assertEqual(launch.returncode, 0, launch.stderr)
        staged = False
        try:
            staging = os.path.join(self.environment.client.mount, ".mdma", "staging")
            for _ in range(120):
                status = self.nfs.run_on_client(
                    f"find {shlex.quote(staging)} -type f -size +1M -print -quit 2>/dev/null"
                )
                if status.stdout.strip():
                    staged = True
                    break
                if self.nfs.run_on_client(
                    f"test -e {shlex.quote(worker_paths['status'])}"
                ).returncode == 0:
                    break
                import time
                time.sleep(0.1)
            self.assertTrue(staged, "the live import did not write staging bytes through NFS")
            mount = self.nfs.verify_genuine_mount()
            self.assertIn("nfs", mount["fstype"])
            self.nfs.run_on_client(f"touch {shlex.quote(relay_paths['cut'])}")
            cut_armed = False
            for _ in range(100):
                events = self.nfs.run_on_client(
                    f"cat {shlex.quote(relay_paths['events'])} 2>/dev/null"
                ).stdout
                if "CUT-ARMED " in events:
                    cut_armed = True
                    break
                import time
                time.sleep(0.1)
            self.assertTrue(cut_armed, "relay did not hold an active mdma SSH connection")

            # While the relay holds the interrupted backend call open, an
            # independent importer must observe the still-held source claim.
            competing = self._mdma("import", source, config=route_config)
            self.assertNotEqual(competing.returncode, 0, competing.stdout)
            self.assertRegex(
                (competing.stderr or competing.stdout).lower(),
                "already claimed|already in use|busy",
            )
            cut_seen = False
            for _ in range(50):
                events = self.nfs.run_on_client(
                    f"cat {shlex.quote(relay_paths['events'])} 2>/dev/null"
                ).stdout
                if "CUT " in events:
                    cut_seen = True
                    break
                import time
                time.sleep(0.1)
            self.assertTrue(cut_seen, "relay did not close the active mdma SSH connection")
        finally:
            # Restore the real SSH path by terminating only this relay, then
            # let the import worker report its unresolved result.
            self.nfs.run_on_client(f"kill -TERM {shlex.quote(relay_pid)} 2>/dev/null || true")
            self.nfs.run_on_client(
                "for i in $(seq 1 50); do kill -0 " + shlex.quote(relay_pid)
                + " 2>/dev/null || break; sleep 0.1; done"
            )
        finished = self.nfs.run_on_client(
            f"for i in $(seq 1 180); do test -e {shlex.quote(worker_paths['status'])} && break; "
            "sleep 1; done; "
            f"test -e {shlex.quote(worker_paths['status'])} && "
            f"cat {shlex.quote(worker_paths['status'])}"
        )
        self.assertEqual(finished.returncode, 0, "interrupted mdma worker did not exit")
        import_rc = int(finished.stdout.strip().splitlines()[-1])
        self.assertNotEqual(import_rc, 0, "SSH-interrupted import incorrectly confirmed success")
        after_cut = self._media_relative_paths()
        self.assertEqual(
            after_cut - before,
            set(),
            "the interrupted import published media despite losing its SSH authority",
        )
        self.assertIn("nfs", self.nfs.verify_genuine_mount()["fstype"])
        recovered = self._mdma("import", source, config=self.config_path)
        self.assertEqual(recovered.returncode, 0, recovered.stdout + recovered.stderr)
        job_id = json.loads(recovered.stdout)["job_id"]
        verified = self._mdma("verify", job_id, config=self.config_path)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        landed = sorted(self._media_relative_paths() - before)
        self.assertEqual(len(landed), 1, landed)
        self.addCleanup(
            self.nfs.run_on_client,
            f"rm -f {shlex.quote(os.path.join(self.environment.client.mount, landed[0]))}",
        )
        evidence_report.record_evidence(
            "nfs-ssh-loss", "nfs.ssh-loss",
            {
                "ssh_cut": True,
                "import_exit": import_rc,
                "verify_exit": verified.returncode,
                "transport": (
                    "mdma backend SSH via isolated client-guest relay; NFSv4 stayed mounted"
                ),
                "interruption": (
                    "active mdma backend SSH connection cut after NFS staging bytes were observed"
                ),
                "source_claim": "independent competing import was rejected while cut was pending",
                "confirmation_withheld": True,
                "fresh_recovery": "new import invocation and independent verify passed",
                "guest_code_sha256": self.guest_code_sha256,
            },
        )


if __name__ == "__main__":
    unittest.main()
