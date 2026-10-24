"""Desktop readiness reports real dependencies without activating services."""

import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from testenv import checks, runner
from testenv.controller import Controller
from testenv.registry import get_suite


class DesktopReadinessTests(unittest.TestCase):
    def test_missing_bus_tool_has_an_installation_hint(self):
        with patch.object(checks.shutil, "which", return_value=None), patch.object(
            checks.subprocess, "run"
        ) as run:
            result = checks.run_check("desktop_system_bus")
            self.assertEqual(result.status, "missing")
            self.assertIn("libglib2.0-bin", result.action)
            run.assert_not_called()

    def test_bus_probes_are_read_only_and_select_the_correct_bus(self):
        env = {
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/session",
            "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/system",
        }
        services = {
            "desktop_session_bus": ("/session", None),
            "desktop_system_bus": ("/system", None),
            "desktop_udisks": ("/system", "org.freedesktop.UDisks2"),
            "desktop_polkit": ("/system", "org.freedesktop.PolicyKit1"),
            "desktop_user_systemd": ("/session", "org.freedesktop.systemd1"),
            "desktop_notifications": ("/session", "org.freedesktop.Notifications"),
        }
        for name, (address, service) in services.items():
            with (
                self.subTest(name=name),
                patch.dict(os.environ, env),
                patch.object(checks.shutil, "which", return_value="/usr/bin/gdbus"),
                patch.object(
                    checks.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess(
                        [], 0, "(true,)" if service else "('bus-id',)", ""
                    ),
                ) as run,
            ):
                self.assertTrue(checks.run_check(name).available)
                argv = run.call_args.args[0]
                self.assertIn("unix:path=" + address, argv)
                self.assertIn(
                    "org.freedesktop.DBus.NameHasOwner"
                    if service
                    else "org.freedesktop.DBus.GetId",
                    argv,
                )
                if service:
                    self.assertEqual(argv[-1], service)
                self.assertEqual(run.call_args.kwargs["timeout"], 10)

    def test_missing_service_and_failed_queries_are_not_ready(self):
        for response, expected in (
            (subprocess.CompletedProcess([], 0, "(false,)", ""), "missing"),
            (subprocess.CompletedProcess([], 1, "", "private address"), "unusable"),
            (subprocess.TimeoutExpired("gdbus", 10), "unusable"),
        ):
            with (
                self.subTest(expected=expected),
                patch.dict(os.environ, {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/test"}),
                patch.object(checks.shutil, "which", return_value="gdbus"),
                patch.object(
                    checks.subprocess,
                    "run",
                    **(
                        {"side_effect": response}
                        if isinstance(response, Exception)
                        else {"return_value": response}
                    ),
                ),
            ):
                result = checks.run_check("desktop_notifications")
                self.assertEqual(result.status, expected)
                self.assertTrue(result.action)
                self.assertNotIn("private address", result.detail)

    def test_missing_bus_does_not_attempt_autolaunch(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(checks.shutil, "which", return_value="gdbus"),
            patch.object(checks.os.path, "exists", return_value=False),
            patch.object(checks.subprocess, "run") as run,
        ):
            self.assertEqual(checks.run_check("desktop_session_bus").status, "missing")
            run.assert_not_called()

    def test_reader_and_media_require_explicit_operator_confirmation(self):
        for reader, media, expected in (
            ("", "", False),
            ("1", "", False),
            ("", "1", False),
            ("yes", "1", False),
            ("1", "1", True),
        ):
            with (
                self.subTest(reader=reader, media=media),
                patch.dict(
                    os.environ,
                    {
                        "MDMA_DESKTOP_READER_READY": reader,
                        "MDMA_DESKTOP_MEDIA_READY": media,
                    },
                ),
            ):
                self.assertEqual(checks.desktop_media_check().available, expected)

    def test_readiness_collects_all_checks_despite_missing_prerequisites(self):
        suite = get_suite("desktop")
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(
                checks,
                "run_check",
                side_effect=lambda name, **kw: checks.CheckResult(
                    name, "missing", "unavailable", action="setup required"
                ),
            ) as probe,
            patch.object(
                checks,
                "feature_check",
                side_effect=lambda name: checks.CheckResult(
                    "feature:" + name, "missing", "not implemented"
                ),
            ),
        ):
            report = runner.readiness("desktop", Controller("host"), results_root=directory)
        self.assertEqual(
            [call.args[0] for call in probe.call_args_list], list(suite.required_tools)
        )
        names = {item["name"] for item in report["checks"]}
        self.assertTrue(set(suite.required_tools).issubset(names))
        self.assertTrue({"feature:" + f for f in suite.required_features}.issubset(names))
        self.assertEqual(report["mode"], "readiness")
        self.assertEqual(report["counts"]["passed"], 0)
