"""Unit tests for the strict suite runner and evidence reports.

These tests exercise the runner logic without docker, sshd or a desktop
session: prerequisite evaluation, distinct nonzero outcomes, class-level
skip accounting, redaction and report schema consistency.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(WORKSPACE, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from testenv import checks, dbusenv  # noqa: E402
from testenv import report as report_mod  # noqa: E402
from testenv import runner as runner_mod  # noqa: E402
from testenv.controller import Controller, select_controller  # noqa: E402
from testenv.registry import SUITES, Suite, get_suite  # noqa: E402

from tests.helpers import BaseCase  # noqa: E402


def _ok(name: str = "tool") -> checks.CheckResult:
    return checks.CheckResult(name, "ok", "present", version="1.0")


class RegistryCase(BaseCase):
    def test_all_suites_have_unique_ids_and_titles(self) -> None:
        self.assertEqual(len(SUITES), len({s.id for s in SUITES.values()}))
        for suite in SUITES.values():
            self.assertTrue(suite.title)
            self.assertTrue(suite.description)

    def test_unknown_suite_names_the_available_suites(self) -> None:
        with self.assertRaises(KeyError) as ctx:
            get_suite("does-not-exist")
        self.assertIn("core", str(ctx.exception))

    def test_invalid_controller_mode_is_rejected_without_fallback(self) -> None:
        with self.assertRaises(ValueError):
            select_controller("emulated")

    def test_controller_requirements_follow_the_selected_mode(self) -> None:
        suite = SUITES["ssh-remote"]
        container = Controller("container").requirements_for(
            suite.container_capabilities, suite.host_requirements
        )
        host = Controller("host").requirements_for(
            suite.container_capabilities, suite.host_requirements
        )
        self.assertIn("docker_daemon", container)
        self.assertNotIn("docker_daemon", host)
        self.assertIn("external_ssh_service", host)


class PrerequisiteCase(BaseCase):
    def suite(self, **kwargs) -> Suite:
        defaults = dict(
            id="probe",
            title="probe",
            description="probe suite",
            pytest_selection=(),
            required_tools=(),
            required_features=(),
        )
        defaults.update(kwargs)
        return Suite(**defaults)

    def test_missing_tool_yields_environment_unavailable_with_action(self) -> None:
        suite = self.suite(required_tools=("definitely-missing-tool",))
        with patch.object(checks, "run_check", return_value=checks.CheckResult(
            "definitely-missing-tool", "missing", "gone", action="install it"
        )):
            results, code = runner_mod.evaluate_prerequisites(suite, Controller("host"))
        self.assertEqual(code, report_mod.EXIT_ENVIRONMENT_UNAVAILABLE)
        self.assertFalse(results[-1].available)
        self.assertEqual(results[-1].action, "install it")

    def test_missing_feature_yields_feature_unavailable(self) -> None:
        suite = self.suite(required_features=("definitely_absent_feature",))
        missing = checks.CheckResult("feature:x", "missing", "absent")
        with patch.object(checks, "feature_check", return_value=missing):
            results, code = runner_mod.evaluate_prerequisites(suite, Controller("host"))
        self.assertEqual(code, report_mod.EXIT_FEATURE_UNAVAILABLE)

    def test_satisfied_prerequisites_allow_running(self) -> None:
        suite = self.suite(required_tools=("ssh",), required_features=("feat",))
        with patch.object(checks, "run_check", return_value=_ok()), patch.object(
            checks, "feature_check", return_value=_ok("feature:feat")
        ):
            results, code = runner_mod.evaluate_prerequisites(suite, Controller("host"))
        self.assertIsNone(code)
        self.assertTrue(all(r.available for r in results))


class ReportCase(BaseCase):
    def test_worktree_content_identity_includes_untracked_nonignored_files(self) -> None:
        repository = self.path("revision-repo")
        os.makedirs(repository)
        subprocess.run(["git", "init", "-q", repository], check=True)
        subprocess.run(
            ["git", "-C", repository, "-c", "user.name=Test", "-c",
             "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "base"],
            check=True,
        )
        first = report_mod.git_revision(repository)["worktree_content_sha256"]
        with open(os.path.join(repository, "untracked.py"), "w", encoding="utf-8") as stream:
            stream.write("value = 1\n")
        second = report_mod.git_revision(repository)["worktree_content_sha256"]
        self.assertNotEqual(first, second)
        with open(os.path.join(repository, "untracked.py"), "w", encoding="utf-8") as stream:
            stream.write("value = 2\n")
        self.assertNotEqual(second, report_mod.git_revision(repository)["worktree_content_sha256"])

    def test_redaction_removes_private_keys_and_secret_assignments(self) -> None:
        synthetic = (
            "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n"
            "-----END OPENSSH PRIVATE KEY-----\n"
            "MDMA_TEST_TOKEN=supersecretvalue\n"
            "normal=kept\n"
        )
        cleaned = report_mod.redact(synthetic)
        self.assertNotIn("b3BlbnNzaC1rZXktdjEAAAAA", cleaned)
        self.assertNotIn("supersecretvalue", cleaned)
        self.assertIn("MDMA_TEST_TOKEN=[REDACTED]", cleaned)
        self.assertIn("normal=kept", cleaned)

    def test_environment_details_contain_only_allowlisted_versions(self) -> None:
        results = [
            _ok("sshd"),
            checks.CheckResult("sshd2", "missing", "gone"),
        ]
        details = report_mod.environment_details(results, extra={"kernel": "6.1.0-test"})
        self.assertEqual(details["tools"], {"sshd": "1.0"})
        self.assertEqual(details["kernel"], "6.1.0-test")

    def test_report_schema_is_consistent_and_counts_match_scenarios(self) -> None:
        scenarios = [
            report_mod.scenario("a", "passed"),
            report_mod.scenario("b", "failed", "boom"),
            report_mod.scenario("c", "skipped", "why"),
            report_mod.scenario("d", "environment_unavailable", "no server"),
        ]
        payload = report_mod.build_report(
            suite="unit",
            mode="acceptance",
            outcome_code=report_mod.EXIT_TEST_FAILURE,
            controller={"mode": "host"},
            environment={"tools": {}},
            scenarios=scenarios,
            checks=[_ok().as_dict()],
        )
        self.assertEqual(payload["schema"], "mdma.testenv.report")
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["counts"]["passed"], 1)
        self.assertEqual(payload["counts"]["failed"], 1)
        self.assertEqual(payload["counts"]["skipped"], 1)
        self.assertEqual(payload["counts"]["not_run"], 1)
        self.assertEqual(
            payload["outcome"],
            {"code": report_mod.EXIT_TEST_FAILURE, "kind": "test_failure"},
        )

    def test_written_reports_are_parseable_and_summarized(self) -> None:
        payload = report_mod.build_report(
            suite="unit",
            mode="readiness",
            outcome_code=report_mod.EXIT_SUCCESS,
            controller={"mode": "host"},
            environment={"tools": {}},
            scenarios=[],
            checks=[],
        )
        paths = report_mod.write_report(payload, self.path("results/run-1"))
        with open(paths["json"], encoding="utf-8") as stream:
            loaded = json.load(stream)
        self.assertEqual(loaded["run_id"], payload["run_id"])
        with open(paths["summary"], encoding="utf-8") as stream:
            summary = stream.read()
        self.assertIn("readiness", summary)

    def test_scenario_evidence_is_versioned_sanitized_and_rejects_missing_fields(self) -> None:
        path = self.path("scenario-evidence.jsonl")
        with patch.dict(os.environ, {"MDMA_TESTENV_EVIDENCE_FILE": path}):
            report_mod.record_evidence(
                "powerloss-publication", "powerloss.publication",
                {"boundary": "publication", "private_key": "NEVER-RECORD", "scenarios": []},
            )
        records, errors = report_mod.read_evidence(path)
        self.assertEqual(errors, [])
        self.assertEqual(records[0]["schema"], report_mod.EVIDENCE_SCHEMA)
        self.assertEqual(records[0]["version"], report_mod.EVIDENCE_VERSION)
        self.assertNotIn("private_key", records[0]["details"])
        errors = runner_mod._required_evidence_errors(SUITES["powerloss"], records)
        self.assertTrue(any("powerloss.publication" in error for error in errors))
        self.assertIn("required evidence record is missing: powerloss.target-receipt", errors)
        self.assertIn("required evidence record is missing: powerloss.local-commit", errors)
        self.assertIn("required evidence record is missing: powerloss.cleanup", errors)

    def test_powerloss_evidence_requires_actual_filesystems_and_disk_formats(self) -> None:
        suite = SUITES["powerloss"]
        record = {
            "kind": "powerloss.publication",
            "details": {
                "boundary": "publication",
                "storage_stack": {
                    "filesystem": {
                        "target": {
                            "mountpoint": "/srv/target",
                            "source": "/dev/vdb1",
                            "filesystem": "ext4",
                        },
                        "state": {
                            "mountpoint": "/home/mdmatest/.local/state",
                            "source": "/dev/vdc1",
                            "filesystem": "ext4",
                        },
                    },
                    "disk_mapping": {
                        "qemu_drive_order": ["os.qcow2", "destination.qcow2", "state.qcow2"],
                        "guest_mounts": {
                            "target": {
                                "mountpoint": "/srv/target",
                                "source": "/dev/vdb1", "filesystem": "ext4",
                            },
                            "state": {
                                "mountpoint": "/home/mdmatest/.local/state",
                                "source": "/dev/vdc1", "filesystem": "ext4",
                            },
                        },
                    },
                    "disk_formats": {
                        "os.qcow2": "qcow2", "destination.qcow2": "qcow2",
                        "state.qcow2": "qcow2",
                    },
                    "accelerator": "kvm",
                    "cache_mode": "none",
                },
                "guest_pid": 123,
                "disks": ["os.qcow2", "destination.qcow2", "state.qcow2"],
                "guest_code_sha256": "a" * 64,
                "scenarios": [{"id": "powerloss.publication", "status": "passed"}],
            },
        }
        errors = runner_mod._required_evidence_errors(suite, [record])
        self.assertFalse(any("powerloss.publication" in error for error in errors), errors)

        record["details"]["storage_stack"]["filesystem"] = {}
        record["details"]["storage_stack"]["disk_formats"] = {}
        errors = runner_mod._required_evidence_errors(suite, [record])
        self.assertTrue(any("verified target filesystem" in error for error in errors))
        self.assertTrue(any("verified state filesystem" in error for error in errors))
        self.assertTrue(any("no verified disk format" in error for error in errors))

    def test_powerloss_measured_storage_rejects_corrupted_nested_evidence(self) -> None:
        # Shape and values captured from a real KVM acceptance report.
        mounts = {
            "target": {
                "mountpoint": "/srv/mdma-target",
                "source": "/dev/vdb",
                "filesystem": "ext4",
            },
            "state": {
                "mountpoint": "/home/mdmatest/.local/state",
                "source": "/dev/vdc",
                "filesystem": "ext4",
            },
        }
        disks = ["os.qcow2", "destination.qcow2", "state.qcow2"]
        details = {
            "boundary": "publication",
            "disks": disks,
            "guest_pid": 201974,
            "guest_code_sha256": "81f36351eb4509207f4dfb3182554def4a8a96bd0c04699cb343d0e757db19a1",
            "scenarios": [{"id": "powerloss.boundary:publication", "status": "passed"}],
            "storage_stack": {
                "accelerator": "kvm",
                "cache_mode": "none",
                "filesystem": mounts,
                "disk_formats": dict.fromkeys(disks, "qcow2"),
                "disk_mapping": {"qemu_drive_order": disks, "guest_mounts": mounts},
            },
        }

        def errors(record):
            return [
                error
                for error in runner_mod._required_evidence_errors(
                    SUITES["powerloss"], [{"kind": "powerloss.publication", "details": record}]
                )
                if "powerloss.publication" in error
            ]

        self.assertEqual(errors(details), [])
        mutations = [
            ("disk_formats", "not a mapping"),
            ("disk_formats", dict.fromkeys(disks, [])),
            ("disk_formats", {**dict.fromkeys(disks, "qcow2"), "unrelated.qcow2": "qcow2"}),
            (
                "disk_mapping",
                {"qemu_drive_order": disks, "guest_mounts": {"target": {"source": "/dev/vdb"}}},
            ),
            ("disk_mapping", {"qemu_drive_order": ["unrelated.qcow2"], "guest_mounts": mounts}),
            ("disk_mapping", {"qemu_drive_order": list(reversed(disks)), "guest_mounts": mounts}),
            (
                "disk_mapping",
                {
                    "qemu_drive_order": disks,
                    "guest_mounts": {**mounts, "state": {**mounts["state"], "source": "/dev/vdd"}},
                },
            ),
            ("filesystem", {**mounts, "state": {**mounts["state"], "filesystem": []}}),
        ]
        for field, value in mutations:
            with self.subTest(field=field, value=value):
                corrupted = copy.deepcopy(details)
                corrupted["storage_stack"][field] = value
                self.assertTrue(errors(corrupted))

    def test_powerloss_cleanup_is_reported_as_complete_or_retained(self) -> None:
        suite = SUITES["powerloss"]
        complete = [{
            "kind": "powerloss.cleanup",
            "details": {
                "status": "complete",
                "retained": [],
                "locks_released": True,
                "guest_identity": {"name": "powerloss", "pid": 123},
                "action": "guest stopped; locks released",
            },
        }]
        retained = [{
            "kind": "powerloss.cleanup",
            "details": {
                "status": "retained",
                "retained": ["guest powerloss pid 123"],
                "locks_released": False,
                "guest_identity": {"name": "powerloss", "pid": 123},
                "action": "exit not observed in time",
            },
        }]
        self.assertEqual(runner_mod._cleanup_from_evidence(suite, complete)["status"], "complete")
        report = runner_mod._cleanup_from_evidence(suite, retained)
        self.assertEqual(report["status"], "retained")
        self.assertEqual(report["retained"], ["guest powerloss pid 123"])


class JunitParsingCase(BaseCase):
    def _write_junit(self, body: str) -> str:
        path = self.path("junit.xml")
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(body)
        return path

    def test_failure_skip_and_pass_are_distinguished(self) -> None:
        path = self._write_junit(
            "<testsuite tests='3'>"
            "<testcase classname='C' name='a'><failure message='boom'/></testcase>"
            "<testcase classname='C' name='b'><skipped message='no server'/></testcase>"
            "<testcase classname='C' name='c'/></testsuite>"
        )
        scenarios, _ = runner_mod.parse_junit(path)
        statuses = {s["id"]: s["status"] for s in scenarios}
        self.assertEqual(
            statuses,
            {"C.a": "failed", "C.b": "skipped", "C.c": "passed"},
        )

    def test_class_level_skips_are_detected(self) -> None:
        path = self._write_junit(
            "<testsuite tests='2'>"
            "<testcase classname='Pkg.Klass' name='a'><skipped message='x'/></testcase>"
            "<testcase classname='Pkg.Klass' name='b'><skipped message='x'/></testcase>"
            "<testcase classname='Pkg.Other' name='c'/></testsuite>"
        )
        scenarios, _ = runner_mod.parse_junit(path)
        self.assertEqual(runner_mod._class_level_skips(scenarios), ["Pkg.Klass"])


class RunnerOutcomeCase(BaseCase):
    """End-to-end outcome behavior using a tiny synthetic suite."""

    def _run_synthetic(
        self,
        junit_body: str | None,
        selection_file: str,
        pytest_rc: int = 0,
        **suite_overrides,
    ) -> tuple[int, dict]:
        defaults = dict(
            id="synthetic",
            title="synthetic",
            description="synthetic",
            pytest_selection=(selection_file,),
        )
        defaults.update(suite_overrides)
        suite = Suite(**defaults)
        if suite.pytest_selection:
            self.assertTrue(os.path.exists(os.path.join(WORKSPACE, selection_file)))
        junit = self.path("junit.xml")
        if junit_body is not None:
            with open(junit, "w", encoding="utf-8") as stream:
                stream.write(junit_body)
        # parse_junit(junit) returns ([], {}) for the absent file, which is
        # exactly the zero-cases situation under test.
        with patch.object(runner_mod, "get_suite", return_value=suite), patch.object(
            runner_mod, "_run_pytest", return_value=pytest_rc
        ), patch.object(
            runner_mod, "parse_junit", return_value=runner_mod.parse_junit(junit)
        ):
            code, payload = runner_mod.run_suite(
                "synthetic",
                Controller("host"),
                results_root=self.path("results"),
            )
        return code, payload

    def test_zero_executed_cases_is_incomplete(self) -> None:
        empty_junit = "<testsuite tests='0'/>"
        code, payload = self._run_synthetic(empty_junit, "tests/__init__.py")
        self.assertEqual(code, report_mod.EXIT_INCOMPLETE)
        self.assertEqual(payload["outcome"]["kind"], "incomplete")

    def test_class_level_skip_in_mandatory_suite_is_incomplete(self) -> None:
        junit = (
            "<testsuite tests='1'>"
            "<testcase classname='Klass' name='a'><skipped message='hidden sshd'/></testcase>"
            "</testsuite>"
        )
        code, payload = self._run_synthetic(junit, "tests/__init__.py")
        self.assertEqual(code, report_mod.EXIT_INCOMPLETE)
        self.assertTrue(
            any("class-level" in s["detail"] for s in payload["scenarios"])
        )

    def test_single_skip_next_to_passes_fails_a_mandatory_suite(self) -> None:
        junit = (
            "<testsuite tests='2'>"
            "<testcase classname='Klass' name='a'></testcase>"
            "<testcase classname='Klass' name='b'><skipped message='partial'/></testcase>"
            "</testsuite>"
        )
        code, payload = self._run_synthetic(junit, "tests/__init__.py")
        self.assertEqual(code, report_mod.EXIT_INCOMPLETE)
        self.assertTrue(
            any(
                "mandatory suite has skipped cases" in s["detail"]
                for s in payload["scenarios"]
            )
        )

    def test_unsuccessful_pytest_exit_is_never_a_success(self) -> None:
        junit = (
            "<testsuite tests='1'>"
            "<testcase classname='Klass' name='a'/></testcase>"
            "</testsuite>"
        )
        code, payload = self._run_synthetic(
            junit, "tests/__init__.py", pytest_rc=2
        )
        self.assertEqual(code, report_mod.EXIT_INCOMPLETE)
        self.assertTrue(any("rc=2" in s["detail"] for s in payload["scenarios"]))

    def test_suite_without_scenarios_is_rejected_outright(self) -> None:
        code, payload = self._run_synthetic(None, "tests/__init__.py", pytest_selection=())
        self.assertEqual(code, report_mod.EXIT_INCOMPLETE)
        self.assertTrue(
            any("declares no scenarios" in s["detail"] for s in payload["scenarios"])
        )

    def test_failures_are_test_failure_and_reports_are_written(self) -> None:
        junit = (
            "<testsuite tests='2'>"
            "<testcase classname='Klass' name='a'><failure message='boom'/></testcase>"
            "<testcase classname='Klass' name='b'/></testsuite>"
        )
        code, payload = self._run_synthetic(junit, "tests/__init__.py")
        self.assertEqual(code, report_mod.EXIT_TEST_FAILURE)
        self.assertEqual(payload["counts"]["failed"], 1)
        self.assertTrue(os.path.isfile(payload["report_path"]))
        with open(payload["report_path"], encoding="utf-8") as stream:
            stored = json.load(stream)
        self.assertEqual(stored["schema"], "mdma.testenv.report")
        self.assertEqual(stored["mode"], "acceptance")

    def test_absent_required_selection_is_feature_unavailable(self) -> None:
        suite = Suite(
            id="absent",
            title="absent",
            description="absent",
            pytest_selection=("tests/test_definitely_absent.py",),
        )
        with patch.object(runner_mod, "get_suite", return_value=suite):
            code, payload = runner_mod.run_suite(
                "absent", Controller("host"), results_root=self.path("results")
            )
        self.assertEqual(code, report_mod.EXIT_FEATURE_UNAVAILABLE)
        self.assertTrue(
            any(s["status"] == "feature_unavailable" for s in payload["scenarios"])
        )


class DbusProbeIntegrationCase(BaseCase):
    """The dbus suite records isolated-bus readiness alongside its failure."""

    def test_dbus_suite_declares_the_probe_and_designated_interpreter(self) -> None:
        self.assertTrue(SUITES["dbus"].dbus_probes)
        with patch.dict(os.environ, {"MDMA_DESKTOP_PYTHON": "/opt/desktop/python"}):
            self.assertEqual(checks.desktop_python(), "/opt/desktop/python")

    def test_acceptance_records_probe_scenarios_on_feature_failure(self) -> None:
        probe = [report_mod.scenario("dbus.session-bus.isolated", "passed")]
        with patch.object(runner_mod, "_dbus_probe_scenarios", return_value=probe), patch.object(
            checks, "feature_check",
            return_value=checks.CheckResult("feature:dbus_contracts", "missing", "fixture absent"),
        ):
            code, payload = runner_mod.run_suite(
                "dbus", Controller("host"), results_root=self.path("results")
            )
        # Simulate absent D-Bus feature contracts independently of the checkout. The
        # suite must fail as feature_unavailable - never as a passed empty
        # suite - while still recording the isolated-bus evidence.
        self.assertEqual(code, report_mod.EXIT_FEATURE_UNAVAILABLE)
        ids = [s["id"] for s in payload["scenarios"]]
        self.assertIn("dbus.session-bus.isolated", ids)
        self.assertTrue(
            any(s["status"] == "feature_unavailable" for s in payload["scenarios"])
        )

    def test_failed_bus_probe_blocks_even_when_feature_contracts_pass(self) -> None:
        suite = Suite(
            id="dbus-probe-test",
            title="dbus probe test",
            description="mandatory bus probe",
            pytest_selection=("tests/test_testenv_runner.py",),
            dbus_probes=True,
        )
        probe = [
            report_mod.scenario("dbus.session-bus.connect", "passed"),
            report_mod.scenario("dbus.daemon.cleaned-up", "failed", "daemon remained alive"),
        ]
        with patch.object(runner_mod, "get_suite", return_value=suite), patch.object(
            runner_mod, "_dbus_probe_scenarios", return_value=probe
        ), patch.object(runner_mod, "_run_pytest", return_value=0):
            code, payload = runner_mod.run_suite(
                "dbus-probe-test", Controller("host"), results_root=self.path("results")
            )
        self.assertEqual(code, report_mod.EXIT_ENVIRONMENT_UNAVAILABLE)
        self.assertTrue(any(s["status"] == "failed" for s in payload["scenarios"]))
        self.assertIn("private_dbus_probes", [c["name"] for c in payload["checks"]])

    def test_unavailable_bus_probe_is_reported_and_blocks_acceptance(self) -> None:
        suite = Suite(
            id="dbus-probe-test",
            title="dbus probe test",
            description="mandatory bus probe",
            pytest_selection=("tests/test_testenv_runner.py",),
            dbus_probes=True,
        )
        probe = [
            report_mod.scenario(
                "dbus.private-bus-probes",
                "environment_unavailable",
                "dbus-daemon missing",
            )
        ]
        with patch.object(runner_mod, "get_suite", return_value=suite), patch.object(
            runner_mod, "_dbus_probe_scenarios", return_value=probe
        ), patch.object(runner_mod, "_run_pytest", return_value=0):
            code, payload = runner_mod.run_suite(
                "dbus-probe-test", Controller("host"), results_root=self.path("results")
            )
        self.assertEqual(code, report_mod.EXIT_ENVIRONMENT_UNAVAILABLE)
        self.assertEqual(payload["scenarios"][0]["status"], "environment_unavailable")

    def test_readiness_records_probe_scenarios(self) -> None:
        probe = [report_mod.scenario("dbus.system-test-bus.isolated", "passed")]
        with patch.object(runner_mod, "_dbus_probe_scenarios", return_value=probe):
            payload = runner_mod.readiness(
                "dbus", Controller("host"), results_root=self.path("results")
            )
        self.assertEqual(payload["mode"], "readiness")
        self.assertIn(
            "dbus.system-test-bus.isolated", [s["id"] for s in payload["scenarios"]]
        )

    def test_non_ok_aggregate_blocks_runner_and_is_visible_in_readiness(self) -> None:
        suite = Suite(
            id="dbus-probe-test",
            title="probe",
            description="probe",
            pytest_selection=("tests/test_testenv_runner.py",),
            dbus_probes=True,
            required_features=("implemented",),
        )
        for status in ("failed", "unavailable", "unexpected"):
            with (
                self.subTest(status=status),
                patch.object(runner_mod, "get_suite", return_value=suite),
                patch.object(
                    dbusenv,
                    "check_test_buses",
                    return_value={
                        "status": status,
                        "detail": "aggregate rejected",
                        "scenarios": [report_mod.scenario("dbus.session.connect", "passed")],
                    },
                ),
                patch.object(checks, "feature_check", return_value=_ok("implemented")),
                patch.object(runner_mod, "_run_pytest", return_value=0) as pytest_run,
                patch.object(
                    runner_mod,
                    "parse_junit",
                    return_value=([report_mod.scenario("feature.contract", "passed")], {}),
                ),
            ):
                probes = runner_mod._dbus_probe_scenarios(suite)
                self.assertTrue(runner_mod._dbus_probe_failure(suite, probes))
                code, payload = runner_mod.run_suite(
                    suite.id, Controller("host"), results_root=self.path("results")
                )
                self.assertEqual(code, report_mod.EXIT_ENVIRONMENT_UNAVAILABLE)
                pytest_run.assert_not_called()
                self.assertTrue(
                    any(
                        s["id"] == "dbus.private-bus-probes" and s["status"] != "passed"
                        for s in payload["scenarios"]
                    )
                )
                ready = runner_mod.readiness(
                    suite.id, Controller("host"), results_root=self.path("ready")
                )
                self.assertTrue(
                    any(
                        s["id"] == "dbus.private-bus-probes" and s["detail"] == "aggregate rejected"
                        for s in ready["scenarios"]
                    )
                )

    def test_failed_dbus_aggregate_keeps_failed_subscenario_detail(self) -> None:
        session = {
            "status": "failed",
            "detail": "",
            "scenarios": [report_mod.scenario("dbus.session.connect", "passed")],
        }
        system = {
            "status": "failed",
            "detail": "",
            "scenarios": [
                report_mod.scenario("dbus.system.connect", "failed", "bus identity mismatch")
            ],
        }
        with patch.object(dbusenv, "check_session_bus", return_value=session), patch.object(
            dbusenv, "check_system_test_bus", return_value=system
        ):
            record = dbusenv.check_test_buses()
        self.assertEqual(record["status"], "failed")
        self.assertIn("dbus.system.connect: bus identity mismatch", record["detail"])


class ChecklistCase(BaseCase):
    CHECKLIST = {
        "sections": [
            {
                "id": "sec",
                "feature": "absent_feature",
                "scenarios": [
                    {"id": "s1", "title": "one", "required": True},
                    {"id": "s2", "title": "two", "required": False},
                ],
            }
        ]
    }

    def test_incomplete_manual_checklist_is_not_a_complete_pass(self) -> None:
        path = self.path("checklist.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(self.CHECKLIST, stream)
        with patch.dict(
            checks.FEATURE_PROBES, {"absent_feature": ("no/such/module.py", "absent")}
        ):
            scenarios, _counts, code = runner_mod.evaluate_checklist(path)
        self.assertEqual(code, report_mod.EXIT_INCOMPLETE)
        statuses = {s["id"]: s["status"] for s in scenarios}
        self.assertEqual(statuses["s1"], "feature_unavailable")
        # The optional scenario is reported but cannot claim acceptance.
        self.assertIn(statuses["s2"], ("feature_unavailable", "manual_pending"))

    def test_all_passed_required_scenarios_complete_the_checklist(self) -> None:
        path = self.path("checklist.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(self.CHECKLIST, stream)
        state_path = self.path("state.json")
        report_mod.store_checklist_state(
            state_path, {"s1": {"status": "passed", "evidence": "manual"}}
        )
        with open(path, encoding="utf-8") as stream:
            checklist = json.load(stream)
        checklist["sections"][0]["feature"] = None
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(checklist, stream)
        os.environ["MDMA_CHECKLIST_STATE"] = state_path
        try:
            scenarios, _counts, code = runner_mod.evaluate_checklist(path)
        finally:
            del os.environ["MDMA_CHECKLIST_STATE"]
        self.assertIsNone(code)
        self.assertEqual(
            {s["id"]: s["status"] for s in scenarios},
            {"s1": "passed", "s2": "manual_pending"},
        )


if __name__ == "__main__":
    unittest.main()
