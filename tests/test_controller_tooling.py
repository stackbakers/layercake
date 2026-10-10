"""Unit tests for controller tooling: path mapping, OS checks, dbus probe."""

from __future__ import annotations

import os
import subprocess
import sys
from unittest.mock import patch

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(WORKSPACE, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import (  # noqa: E402
    checks,
    dbusenv,
    dockerctl,
)

from tests.helpers import BaseCase  # noqa: E402


class HostPathMappingCase(BaseCase):
    def test_workspace_paths_map_to_the_daemon_host(self) -> None:
        with patch.dict(os.environ, {"MDMA_HOST_WORKSPACE": "/srv/work/mdma"}):
            mapped = dockerctl.daemon_host_path("/workspace/tests/data")
        self.assertEqual(mapped, os.path.join("/srv/work/mdma", "tests", "data"))

    def test_missing_host_workspace_is_refused_before_writing(self) -> None:
        with patch.dict(os.environ, {"MDMA_HOST_WORKSPACE": ""}):
            with self.assertRaises(dockerctl.ControllerProvisioningError) as ctx:
                dockerctl.daemon_host_path("/workspace/tests/data")
        self.assertIn("MDMA_HOST_WORKSPACE", str(ctx.exception))

    def test_paths_outside_the_workspace_are_refused(self) -> None:
        with patch.dict(os.environ, {"MDMA_HOST_WORKSPACE": "/srv/work/mdma"}):
            with self.assertRaises(dockerctl.ControllerProvisioningError) as ctx:
                dockerctl.daemon_host_path("/etc/exports.d")
        self.assertIn("named volume", str(ctx.exception))

    def test_unverifiable_host_paths_are_refused_before_test_data(self) -> None:
        with patch.dict(os.environ, {"MDMA_HOST_PROBE_CMD": ""}):
            with self.assertRaises(dockerctl.ControllerProvisioningError) as ctx:
                dockerctl.verify_host_path("/definitely/not/here")
        self.assertIn("remote", str(ctx.exception))

    def test_remote_probe_verifies_the_mapping(self) -> None:
        with patch.dict(
            os.environ,
            {"MDMA_HOST_PROBE_CMD": "test -d {path}"},
        ), patch.object(
            dockerctl.subprocess,
            "run",
            return_value=dockerctl.subprocess.CompletedProcess([], 0),
        ) as run:
            dockerctl.verify_host_path("/srv/work")
        self.assertIn("test -d /srv/work", run.call_args.args[0][2])

    def test_local_daemon_uses_the_service_endpoint_not_localhost(self) -> None:
        host, port = dockerctl.endpoint_for_service(
            "ssh-test", 22, dockerctl.Controller("container"), "mdma"
        )
        self.assertEqual((host, port), ("ssh-test", 22))

    def test_remote_daemon_requires_an_explicit_endpoint(self) -> None:
        with patch.dict(os.environ, {"DOCKER_HOST": "tcp://daemon:2375"}):
            with self.assertRaises(dockerctl.ControllerProvisioningError) as ctx:
                dockerctl.endpoint_for_service(
                    "ssh-test", 22, dockerctl.Controller("container"), "mdma"
                )
            self.assertIn("MDMA_REMOTE_SERVICE_ENDPOINT", str(ctx.exception))
        with patch.dict(
            os.environ,
            {
                "DOCKER_HOST": "tcp://daemon:2375",
                "MDMA_REMOTE_SERVICE_ENDPOINT": "gateway:2222",
            },
        ):
            host, port = dockerctl.endpoint_for_service(
                "ssh-test", 22, dockerctl.Controller("container"), "mdma"
            )
        self.assertEqual((host, port), ("gateway", 2222))

    def test_cleanup_filters_are_restricted_to_owned_resources(self) -> None:
        filters = dockerctl.owned_resource_filter("mdma")
        self.assertIn("label=mdma.test.owned=true", filters)
        self.assertIn("label=com.docker.compose.project=mdma", filters)


class ResolveBindSourceCase(BaseCase):
    def test_host_mode_verifies_the_path_itself(self) -> None:
        existing = self.path("run-dir")
        os.makedirs(existing)
        resolved = dockerctl.resolve_bind_source(existing, "host")
        self.assertEqual(resolved, existing)

    def test_host_mode_refuses_paths_that_do_not_exist_locally(self) -> None:
        with self.assertRaises(dockerctl.ControllerProvisioningError):
            dockerctl.resolve_bind_source(self.path("absent"), "host")

    def test_container_mode_maps_through_the_workspace_before_verifying(self) -> None:
        with patch.dict(
            os.environ,
            {
                "MDMA_HOST_WORKSPACE": "/srv/work/mdma",
                "DOCKER_HOST": "",
                # The mapped host path is faked here; the probe stands in
                # for the daemon-host verification.
                "MDMA_HOST_PROBE_CMD": "true",
            },
        ):
            resolved = dockerctl.resolve_bind_source(
                os.path.join("/workspace", ".run/ssh-test/run-1"), "container"
            )
        self.assertEqual(
            resolved, os.path.join("/srv/work/mdma", ".run/ssh-test/run-1")
        )

    def test_container_mode_requires_a_probe_even_when_the_path_exists_here(self) -> None:
        # The reviewer's case: a VALID host path such as /srv/work/mdma must
        # not be "verified" by checking the controller's own filesystem.
        with patch.dict(
            os.environ,
            {
                "MDMA_HOST_WORKSPACE": "/srv/work/mdma",
                "DOCKER_HOST": "",
                "MDMA_HOST_PROBE_CMD": "",
            },
        ):
            with self.assertRaises(dockerctl.ControllerProvisioningError) as ctx:
                dockerctl.resolve_bind_source(
                    "/workspace/.run/ssh-test/probe-check", "container"
                )
        self.assertIn("MDMA_HOST_PROBE_CMD", str(ctx.exception))

    def test_non_default_docker_context_counts_as_remote(self) -> None:
        existing = self.path("run-dir")
        os.makedirs(existing)
        context = subprocess.CompletedProcess([], 0, stdout="remote-ctx\n", stderr="")
        with patch.dict(
            os.environ, {"DOCKER_HOST": "", "MDMA_HOST_PROBE_CMD": ""}
        ), patch.object(dockerctl.subprocess, "run", return_value=context):
            with self.assertRaises(dockerctl.ControllerProvisioningError) as ctx:
                dockerctl.resolve_bind_source(existing, "host")
        self.assertIn("MDMA_HOST_PROBE_CMD", str(ctx.exception))

    def test_default_context_keeps_the_local_check(self) -> None:
        existing = self.path("run-dir")
        os.makedirs(existing)
        context = subprocess.CompletedProcess([], 0, stdout="default\n", stderr="")
        with patch.dict(
            os.environ, {"DOCKER_HOST": "", "MDMA_HOST_PROBE_CMD": ""}
        ), patch.object(dockerctl.subprocess, "run", return_value=context):
            resolved = dockerctl.resolve_bind_source(existing, "host")
        self.assertEqual(resolved, existing)

    def test_remote_daemon_requires_an_explicit_probe_command(self) -> None:
        existing = self.path("run-dir")
        os.makedirs(existing)
        with patch.dict(
            os.environ,
            {"DOCKER_HOST": "tcp://daemon:2375", "MDMA_HOST_PROBE_CMD": ""},
        ):
            with self.assertRaises(dockerctl.ControllerProvisioningError) as ctx:
                dockerctl.resolve_bind_source(existing, "host")
        self.assertIn("MDMA_HOST_PROBE_CMD", str(ctx.exception))


class OsReleaseCase(BaseCase):
    def test_designated_environment_is_accepted(self) -> None:
        path = self.path("os-release")
        with open(path, "w", encoding="utf-8") as stream:
            stream.write('ID=ubuntu\nVERSION_ID="26.04"\nPRETTY_NAME="Ubuntu 26.04.1 LTS"\n')
        result = checks.os_release_check(path)
        self.assertTrue(result.available)
        self.assertEqual(result.detail, "Ubuntu 26.04")
        self.assertEqual(result.version, "26.04")

    def test_unsupported_versions_are_rejected(self) -> None:
        path = self.path("os-release")
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("ID=ubuntu\nVERSION_ID=24.04\n")
        result = checks.os_release_check(path)
        self.assertFalse(result.available)
        self.assertIn("unsupported", result.detail)

    def test_parse_handles_quoted_values(self) -> None:
        release = checks.parse_os_release('ID="ubuntu"\nVERSION_ID=26.04\n\nNAME=U\n')
        self.assertEqual(release, {"ID": "ubuntu", "VERSION_ID": "26.04", "NAME": "U"})


class DbusProbeCase(BaseCase):
    def test_probe_command_uses_dbus_run_session_without_host_bus(self) -> None:
        argv = dbusenv.bus_probe_command(python=".venv-desktop/bin/python")
        self.assertEqual(argv[0], "dbus-run-session")
        self.assertIn("--", argv)
        self.assertIn(".venv-desktop/bin/python", argv)
        self.assertIn("Gio", dbusenv.PROBE_SCRIPT)

    def test_probe_script_requires_isolation_and_teardown_evidence(self) -> None:
        for token in (
            "DBUS_SESSION_BUS_ADDRESS",
            "DBUS_SYSTEM_BUS_ADDRESS",
            "MDMA_DBUS_EXPECTED_ADDRESS",
            "service_connect",
            "subprocess_connect",
            "name_released",
        ):
            self.assertIn(token, dbusenv.PROBE_SCRIPT)
        # Both bus kinds are selectable and neither touches a host default.
        self.assertIn("MDMA_DBUS_PROBE_BUS", dbusenv.PROBE_SCRIPT)
        self.assertIn("Gio.BusType.SYSTEM", dbusenv.PROBE_SCRIPT)
        self.assertIn("address_matches", dbusenv.PROBE_SCRIPT)

    def test_session_wrapper_clears_contaminated_bus_addresses(self) -> None:
        env = {
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/host/session",
            "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/host/system",
            "MDMA_DBUS_PROBE_BUS": "system",
        }
        with patch.dict(os.environ, env, clear=True), patch.object(
            dbusenv, "_run_probe", return_value={"bus": "session", "isolated": True}
        ) as run_probe:
            dbusenv.check_session_bus("python3")
        passed_env = run_probe.call_args.args[1]
        self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", passed_env)
        self.assertNotIn("DBUS_SYSTEM_BUS_ADDRESS", passed_env)
        self.assertEqual(passed_env["MDMA_DBUS_PROBE_BUS"], "session")

    def test_system_test_bus_uses_a_private_system_configuration(self) -> None:
        # The private system bus is a real system-type daemon on a private
        # socket, not a passthrough of the host system bus.
        self.assertIn("<type>system</type>", dbusenv.SYSTEM_BUS_CONFIG)
        self.assertIn("unix:tmpdir={tmpdir}", dbusenv.SYSTEM_BUS_CONFIG)
        self.assertIn("DBUS_SYSTEM_BUS_ADDRESS", dbusenv.PROBE_SCRIPT)

    @staticmethod
    def _ok_bus() -> dict:
        return {"status": "ok", "detail": "", "scenarios": []}

    @staticmethod
    def _system_bus(cleanup_status: str = "passed") -> dict:
        return {
            "status": "ok" if cleanup_status == "passed" else "failed",
            "detail": "",
            "scenarios": [
                {
                    "id": "dbus.system-test-bus.daemon-cleanup",
                    "status": cleanup_status,
                    "detail": "private child exited and its temporary files were removed",
                }
            ],
        }

    def test_combined_probe_uses_exact_private_daemon_cleanup_evidence(self) -> None:
        # Unrelated host dbus-daemon activity must not affect this result; the
        # aggregate follows the cleanup result for its own private child.
        with patch.object(dbusenv, "check_session_bus", return_value=self._ok_bus()), patch.object(
            dbusenv, "check_system_test_bus", return_value=self._system_bus()
        ):
            result = dbusenv.check_test_buses(python="python3")
        ids = [s["id"] for s in result["scenarios"]]
        self.assertIn("dbus.daemon.cleaned-up", ids)
        self.assertEqual(result["status"], "ok")

    def test_combined_probe_reports_private_daemon_cleanup_failure(self) -> None:
        with patch.object(dbusenv, "check_session_bus", return_value=self._ok_bus()), patch.object(
            dbusenv, "check_system_test_bus", return_value=self._system_bus("failed")
        ):
            result = dbusenv.check_test_buses(python="python3")
        self.assertEqual(result["status"], "failed")
        teardown = [s for s in result["scenarios"] if s["id"] == "dbus.daemon.cleaned-up"][0]
        self.assertEqual(teardown["status"], "failed")
        self.assertIn("private child exited", teardown["detail"])


if __name__ == "__main__":
    import unittest

    unittest.main()
