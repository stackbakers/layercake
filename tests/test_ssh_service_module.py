"""Unit tests for the ssh-test service tooling and the interruption proxy.

These tests need no docker and no external server: manifests and command
construction are pure, the external-server interface runs against the
local ``ssh`` stub, and the cutting proxy is exercised with real local
sockets.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from unittest.mock import patch

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(WORKSPACE, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import (  # noqa: E402
    dockerctl,
    ssh_service,
)

from tests.helpers import BaseCase  # noqa: E402
from tests.remote_ssh_fixture import CuttingProxy  # noqa: E402


def _manifest(**overrides) -> dict:
    manifest = {
        "schema": ssh_service.MANIFEST_SCHEMA,
        "schema_version": ssh_service.MANIFEST_VERSION,
        "run_id": "unit",
        "controller_mode": "host",
        "compose_file": "docker-compose.ssh-test.yml",
        "dev_project": "mdma",
        "project": "mdma-ssh-test-abcd1234",
        "bind_source": "/host/run",
        "endpoint": {"host": "127.0.0.1", "port": 2222},
        "users": {
            "testbash": {"key": "/keys/bash", "shell": "/bin/bash"},
            "testzsh": {"key": "/keys/zsh", "shell": "/bin/zsh"},
        },
        "known_hosts": "/run/known_hosts",
        "run_dir": "/run/unit",
        "resources": {
            "service": "ssh-test",
            "project": "mdma-ssh-test-abcd1234",
            "controller_container": "mdma-devcontainer",
        },
    }
    manifest.update(overrides)
    return manifest


class ManifestCase(BaseCase):
    def test_load_rejects_foreign_documents(self) -> None:
        path = self.path("foreign.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump({"schema": "something.else"}, stream)
        with self.assertRaises(ssh_service.SshServiceError):
            ssh_service.load_manifest(path)

    def test_manifest_round_trip_keeps_secret_material_out(self) -> None:
        manifest = _manifest()
        path = self.path("manifest.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(manifest, stream)
        loaded = ssh_service.load_manifest(path)
        self.assertEqual(loaded["endpoint"]["port"], 2222)
        # The manifest references key paths but never embeds key material.
        self.assertNotIn("PRIVATE KEY", json.dumps(loaded))
        self.assertTrue(
            all(isinstance(user["key"], str) for user in loaded["users"].values())
        )

    def test_helper_absence_commands_cover_the_prohibited_tools(self) -> None:
        commands = " ".join(ssh_service.helper_absence_commands())
        for helper in ("python3", "rsync", "mdma"):
            self.assertIn(helper, commands)


class EndpointDiscoveryCase(BaseCase):
    def test_host_mode_parses_the_published_port(self) -> None:
        result = subprocess.CompletedProcess([], 0, stdout="127.0.0.1:34567\n", stderr="")
        with patch.object(ssh_service, "_run", return_value=result) as run:
            endpoint = ssh_service._compose_port(
                "docker-compose.yml",
                "mdma",
                {"MDMA_SSH_TEST_RUN_DIR": "/host/run", "COMPOSE_PROJECT_NAME": "mdma"},
            )
        self.assertEqual((endpoint.host, endpoint.port), ("127.0.0.1", 34567))
        # The port lookup needs the SAME required run variable as `up`.
        self.assertIn("MDMA_SSH_TEST_RUN_DIR", run.call_args.kwargs["env"])

    def test_unresolvable_port_names_the_operation(self) -> None:
        result = subprocess.CompletedProcess([], 1, stdout="", stderr="no such service")
        with patch.object(ssh_service, "_run", return_value=result):
            with self.assertRaises(ssh_service.SshServiceError) as ctx:
                ssh_service._compose_port("docker-compose.yml", "mdma")
        self.assertIn("port", str(ctx.exception))

    def test_known_hosts_entry_uses_plain_host_for_default_port(self) -> None:
        entry = ssh_service._known_hosts_entry(
            ssh_service.Endpoint("ssh-test", 22), "ssh-ed25519 AAAA...pub"
        )
        self.assertEqual(entry, "ssh-test ssh-ed25519 AAAA...pub\n")

    def test_known_hosts_entry_pins_the_generated_host_key(self) -> None:
        entry = ssh_service._known_hosts_entry(
            ssh_service.Endpoint("127.0.0.1", 2222), "AAAA...pub"
        )
        self.assertEqual(entry, "[127.0.0.1]:2222 AAAA...pub\n")


class AccountCommandCase(BaseCase):
    def test_account_commands_use_strict_host_keys_and_identites(self) -> None:
        argv = ssh_service._account_argv(_manifest(), "testzsh")
        joined = " ".join(argv)
        self.assertIn("StrictHostKeyChecking=yes", joined)
        self.assertIn("IdentitiesOnly=yes", joined)
        self.assertIn("BatchMode=yes", joined)
        self.assertIn("/keys/zsh", joined)
        self.assertIn("testzsh@127.0.0.1", joined)


class TeardownCase(BaseCase):
    """Teardown removes ONLY the owned test resources, by exact name."""

    def test_teardown_targets_only_the_owned_service_network_and_volume(self) -> None:
        path = self.path("manifest.json")
        run_dir = self.path("run")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(_manifest(run_dir=run_dir), stream)
        os.makedirs(run_dir)
        success = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with patch.object(
            ssh_service, "_remove_service_containers", return_value=success
        ) as remove_containers, patch.object(
            ssh_service, "_disconnect_controller", return_value=success
        ) as disconnect, patch.object(
            ssh_service, "_remove_owned_network", return_value=success
        ) as remove_network, patch.object(
            ssh_service, "_remove_owned_volume", return_value=success
        ) as remove_volume:
            cleanup = ssh_service.teardown(path)
        self.assertEqual(cleanup["status"], "complete")
        self.assertFalse(os.path.exists(run_dir))
        # The controller's own network attachment is undone BEFORE the
        # network removal; otherwise Docker refuses to remove the network.
        self.assertEqual(
            disconnect.call_args.args,
            ("mdma-ssh-test-abcd1234-mdma-test", "mdma-devcontainer"),
        )
        # Only the run-scoped test project's exact resources are addressed.
        self.assertEqual(remove_containers.call_args.args[0], "mdma-ssh-test-abcd1234")
        self.assertEqual(
            remove_network.call_args.args[0], "mdma-ssh-test-abcd1234-mdma-test"
        )
        self.assertEqual(
            remove_volume.call_args.args[0], "mdma-ssh-test-abcd1234-ssh-test-archive"
        )
        joined_actions = " ".join(cleanup["actions"])
        self.assertNotIn("down -v", joined_actions)
        self.assertNotIn("--remove-orphans", joined_actions)

    def test_failed_removal_retains_and_reports_instead_of_claiming_success(self) -> None:
        path = self.path("manifest.json")
        run_dir = self.path("run")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(_manifest(run_dir=run_dir), stream)
        os.makedirs(run_dir)
        failure = subprocess.CompletedProcess([], 1, stdout="", stderr="daemon unreachable")
        with patch.object(
            ssh_service, "_remove_service_containers", return_value=failure
        ), patch.object(
            ssh_service, "_disconnect_controller", return_value=failure
        ), patch.object(
            ssh_service, "_remove_owned_network", return_value=failure
        ), patch.object(
            ssh_service, "_remove_owned_volume", return_value=failure
        ):
            cleanup = ssh_service.teardown(path)
        self.assertEqual(cleanup["status"], "retained")
        self.assertTrue(cleanup["retained"])
        # Nothing owned was destroyed while the outcome was uncertain.
        self.assertTrue(os.path.exists(self.path("run")))

    def test_not_found_resources_are_not_reported_as_retained(self) -> None:
        path = self.path("manifest.json")
        run_dir = self.path("run")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(_manifest(run_dir=run_dir), stream)
        os.makedirs(run_dir)
        missing = subprocess.CompletedProcess([], 1, stdout="", stderr="Error: not found")
        with patch.object(
            ssh_service, "_remove_service_containers", return_value=missing
        ), patch.object(
            ssh_service, "_disconnect_controller", return_value=missing
        ), patch.object(
            ssh_service, "_remove_owned_network", return_value=missing
        ), patch.object(
            ssh_service, "_remove_owned_volume", return_value=missing
        ):
            cleanup = ssh_service.teardown(path)
        self.assertEqual(cleanup["status"], "complete")


class TestProjectIsolationCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        # Provisioning asserts host-mode compose behaviour; pin the
        # controller so an ambient TEST_CONTROLLER=container (set by the
        # opt-in devcontainer override) cannot leak a real docker call into
        # this test.
        patcher = patch.dict(os.environ, {"TEST_CONTROLLER": "host"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_test_project_is_distinct_from_the_development_project(self) -> None:
        self.assertEqual(
            ssh_service.test_project("mdma", "abcd1234"), "mdma-ssh-test-abcd1234"
        )
        self.assertNotEqual(
            ssh_service.test_project("mdma", "aaaa"),
            ssh_service.test_project("mdma", "bbbb"),
        )
        with self.assertRaises(ValueError):
            ssh_service.test_project("mdma", "")

    def test_provision_refuses_unverifiable_binds_before_any_compose_call(self) -> None:
        with patch.object(
            ssh_service.dockerctl,
            "resolve_bind_source",
            side_effect=dockerctl.ControllerProvisioningError(
                "the daemon-host path of the workspace is unknown"
            ),
        ), patch.object(ssh_service, "_run") as compose_run:
            with self.assertRaises(dockerctl.ControllerProvisioningError):
                ssh_service.provision(run_root=self.path("runs"))
        # No compose up may happen before the daemon-host bind is verified.
        for call in compose_run.call_args_list:
            argv = call.args[0]
            self.assertNotIn("up", argv)

    def test_every_compose_call_carries_the_required_run_configuration(self) -> None:
        success = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        port = subprocess.CompletedProcess([], 0, stdout="127.0.0.1:2222\n", stderr="")
        original_run = ssh_service._run

        def fake_run(argv, env=None, check=True):
            if argv[:2] == ["docker", "compose"]:
                return port if argv[-1] == "22" else success
            # Real key generation still needs to run.
            return original_run(argv, env=env, check=check)

        with patch.object(
            ssh_service.dockerctl, "resolve_bind_source", return_value="/host/run"
        ), patch.object(
            ssh_service, "_await_banner", return_value=None
        ), patch.object(
            ssh_service, "_verify_generated_host_key", return_value=None
        ), patch.object(
            ssh_service, "_run", side_effect=fake_run
        ) as run:
            manifest = ssh_service.provision(run_root=self.path("runs"))
        compose_envs = [
            call.kwargs.get("env") or {}
            for call in run.call_args_list
            if call.args[0][:2] == ["docker", "compose"]
        ]
        self.assertTrue(compose_envs, "provisioning must call compose")
        for env in compose_envs:
            self.assertIn("MDMA_SSH_TEST_RUN_DIR", env)
        self.assertEqual(manifest["bind_source"], "/host/run")
        self.assertTrue(manifest["project"].startswith("mdma-ssh-test-"))
        self.assertTrue(manifest["service_host"].startswith("mdma-ssh-"))
        self.assertIn("MDMA_SSH_TEST_HOST", compose_envs[0])

    def test_compose_start_error_reports_retained_cleanup_and_recovery_manifest(self) -> None:
        failed = subprocess.CompletedProcess(
            ["docker", "compose", "up"], 1, stdout="", stderr="container start failed"
        )
        cleanup = {
            "status": "retained",
            "retained": ["owned container is still running"],
            "recovery_manifest": "/runs/run-1/recovery.json",
        }
        with patch.object(
            ssh_service.dockerctl, "resolve_bind_source", return_value="/host/run"
        ), patch.object(ssh_service, "_run", return_value=failed), patch.object(
            ssh_service, "_unwind_run", return_value=cleanup
        ) as unwind:
            with self.assertRaises(ssh_service.SshServiceError) as ctx:
                ssh_service.provision(run_root=self.path("runs"))
        unwind.assert_called_once()
        self.assertIn("container start failed", str(ctx.exception))
        self.assertIn("owned container is still running", str(ctx.exception))
        self.assertIn("/runs/run-1/recovery.json", str(ctx.exception))

    def test_failure_after_the_start_unwinds_the_run_resources(self) -> None:
        with patch.object(
            ssh_service.dockerctl, "resolve_bind_source", return_value="/host/run"
        ), patch.object(
            ssh_service,
            "_compose_port",
            side_effect=ssh_service.SshServiceError("cannot resolve port"),
        ), patch.object(
            ssh_service, "_run", return_value=subprocess.CompletedProcess([], 0)
        ), patch.object(
            ssh_service, "_teardown_resources", return_value={"retained": []}
        ) as teardown:
            with self.assertRaises(ssh_service.SshServiceError):
                ssh_service.provision(run_root=self.path("runs"))
        # A successful start followed by a failure must not leak resources.
        teardown.assert_called_once()
        # A fully unwound failure must not leave generated keys behind.
        self.assertEqual(os.listdir(self.path("runs")), [])

    def test_retained_cleanup_keeps_the_run_keys_for_recovery(self) -> None:
        with patch.object(
            ssh_service.dockerctl, "resolve_bind_source", return_value="/host/run"
        ), patch.object(
            ssh_service,
            "_compose_port",
            side_effect=ssh_service.SshServiceError("cannot resolve port"),
        ), patch.object(
            ssh_service, "_run", return_value=subprocess.CompletedProcess([], 0)
        ), patch.object(
            ssh_service,
            "_teardown_resources",
            return_value={"retained": ["network (rm failed)"]},
        ):
            with self.assertRaises(ssh_service.SshServiceError):
                ssh_service.provision(run_root=self.path("runs"))
        # Uncertain cleanup keeps the run directory (with its keys) so the
        # operator can still reconcile the retained resources.
        entries = os.listdir(self.path("runs"))
        self.assertEqual(len(entries), 1)
        run_dir = os.path.join(self.path("runs"), entries[0])
        self.assertTrue(os.path.isdir(run_dir))
        recovery = os.path.join(run_dir, "recovery-manifest.json")
        self.assertTrue(os.path.isfile(recovery))
        loaded = ssh_service.load_manifest(recovery)
        self.assertEqual(loaded["resources"]["project"], loaded["project"])
        self.assertIn("recovery_action", loaded)


class CliCase(BaseCase):
    def test_provision_command_prints_the_manifest_and_succeeds(self) -> None:
        manifest = _manifest(run_dir=self.path("run"))
        manifest["manifest_path"] = self.path("run/manifest.json")
        with patch.object(ssh_service, "provision", return_value=manifest):
            code = ssh_service.main(["provision"])
        self.assertEqual(code, 0)

    def test_teardown_command_fails_when_resources_are_retained(self) -> None:
        path = self.path("manifest.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(_manifest(run_dir=self.path("run")), stream)
        failure = subprocess.CompletedProcess([], 1, stdout="", stderr="daemon unreachable")
        with patch.object(
            ssh_service, "_remove_service_containers", return_value=failure
        ), patch.object(
            ssh_service, "_disconnect_controller", return_value=failure
        ), patch.object(
            ssh_service, "_remove_owned_network", return_value=failure
        ), patch.object(
            ssh_service, "_remove_owned_volume", return_value=failure
        ):
            code = ssh_service.main(["teardown", path])
        self.assertEqual(code, 1)


class CuttingProxyCase(BaseCase):
    def _echo_server(self) -> tuple[socket.socket, int]:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(4)
        accepted: list[socket.socket] = []

        def serve() -> None:
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                accepted.append(conn)

                def echo(conn=conn) -> None:
                    try:
                        while True:
                            data = conn.recv(65536)
                            if not data:
                                break
                            conn.sendall(data)
                    except OSError:
                        pass

                threading.Thread(target=echo, daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()
        return server, server.getsockname()[1]

    def test_proxy_forwards_until_the_barrier_cuts_the_connection(self) -> None:
        server, port = self._echo_server()
        proxy = CuttingProxy("127.0.0.1", port)
        bind_host, bind_port = proxy.start()
        proxy.cut_when(lambda up, down: up >= len(b"hello-forwarded"))
        try:
            client = socket.create_connection((bind_host, bind_port), timeout=10)
            client.settimeout(10)
            client.sendall(b"hello-forwarded")
            time.sleep(0.2)
            # The relay closes both directions once the condition fires.
            self.assertTrue(proxy.wait_for_cut(timeout=10))
        finally:
            proxy.stop()
            server.close()

    def test_proxy_serves_many_connections_and_cuts_only_the_writer(self) -> None:
        server, port = self._echo_server()
        proxy = CuttingProxy("127.0.0.1", port)
        bind_host, bind_port = proxy.start()
        # Only connections that actually write more than the barrier may be
        # cut; capability/identity connections stay untouched.
        proxy.cut_when(lambda up, down: up >= 32)
        try:
            # Capability-style connection: small request, keeps working.
            probe = socket.create_connection((bind_host, bind_port), timeout=10)
            probe.settimeout(10)
            probe.sendall(b"probe")
            self.assertEqual(probe.recv(16), b"probe")
            # A second connection proves the relay keeps accepting.
            probe2 = socket.create_connection((bind_host, bind_port), timeout=10)
            probe2.sendall(b"probe2")
            self.assertEqual(probe2.recv(16), b"probe2")
            self.assertFalse(proxy.cut.is_set())
            self.assertGreaterEqual(proxy.connections, 2)

            writer = socket.create_connection((bind_host, bind_port), timeout=10)
            writer.sendall(b"x" * 64)
            self.assertTrue(proxy.wait_for_cut(timeout=10))
            # The probe connections were not severed; the relay is still up
            # for pre-flight traffic.
            probe.sendall(b"still-alive")
            self.assertEqual(probe.recv(32), b"still-alive")
        finally:
            proxy.stop()
            probe.close()
            probe2.close()
            server.close()


class ExternalInterfaceStubCase(BaseCase):
    """The external interface executes real commands through the ssh stub."""

    def _stub_server(self, remote_base: str):
        from tests.remote_ssh_fixture import ExternalSshServer

        manifest = _manifest()
        server = ExternalSshServer(manifest)
        server.remote_base = remote_base
        # The stub executes commands through local sh -c, so "remote" paths
        # resolve against this test's temporary directory.

        def fake_exec(argv, input=None, timeout=60.0):
            command = argv[-1]
            if input is not None:
                return subprocess.run(
                    ["sh", "-c", command], input=input, capture_output=True, check=False
                )
            return subprocess.run(
                ["sh", "-c", command], capture_output=True, text=True, check=False
            )

        server._exec = fake_exec
        return server

    def test_remote_root_operations_execute_real_commands(self) -> None:
        archive = self.path("archive")
        os.makedirs(archive)
        server = self._stub_server(archive)
        root = server.create_root("flow")
        self.assertTrue(os.path.isdir(root))
        payload_path = os.path.join(root, "media/file.bin")
        server.write_bytes(payload_path, b"payload")
        self.assertTrue(server.exists(payload_path))
        self.assertEqual(server.read_bytes(payload_path), b"payload")
        self.assertEqual(server.listdir(root), ["media"])
        entries = dict(server.walk(root))
        self.assertTrue(entries.get("media"))
        self.assertFalse(entries.get("media/file.bin", True))
        server.remove_root(root)
        self.assertFalse(os.path.exists(root))

    def test_interface_rejects_missing_files(self) -> None:
        archive = self.path("archive")
        os.makedirs(archive)
        server = self._stub_server(archive)
        with self.assertRaises(FileNotFoundError):
            server.read_bytes(os.path.join(archive, "absent.bin"))

    def test_posix_quoting_protects_hostile_remote_paths(self) -> None:
        from mdma.ssh_target import posix_quote

        hostile = "/archive/$(touch /tmp/mdma-pwned) 'quoted'"
        quoted = posix_quote(hostile).decode()
        executed = subprocess.run(["sh", "-c", f"printf %s {quoted}"], capture_output=True)
        self.assertEqual(executed.stdout.decode(), hostile)
        self.assertFalse(os.path.exists("/tmp/mdma-pwned"))


if __name__ == "__main__":
    import unittest

    unittest.main()
