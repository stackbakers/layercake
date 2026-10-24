"""Strict acceptance runner and read-only readiness reporting.

Outcomes and exit codes (see :mod:`testenv.report`):

* ``0`` success - every required scenario executed and passed,
* ``1`` test failure - at least one executed case failed,
* ``2`` environment unavailable - a required tool/controller/endpoint is
  missing or unusable,
* ``3`` feature unavailable - a required feature implementation is absent,
* ``4`` incomplete - a mandatory scenario was skipped, a manual checklist
  is incomplete, or no required case executed at all.

Readiness mode (``test-env``) only reports; it never grants acceptance and
always exits ``0`` when a report could be produced.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from . import checks
from . import report as report_mod
from .controller import Controller, select_controller
from .registry import HOST_REQUIREMENT_HINTS, Suite, get_suite


def _dbus_probe_scenarios(suite: Suite) -> list[dict]:
    """Run the isolated bus readiness probes for a suite that declares them.

    These are readiness observations only: they prove the private session
    and system-test buses are usable and cleaned up through the designated
    desktop interpreter, and never substitute for the D-Bus feature
    contract acceptance (which fails when the feature is absent).
    """
    if not getattr(suite, "dbus_probes", False):
        return []
    from . import dbusenv

    record = dbusenv.check_test_buses(checks.desktop_python())
    scenarios = list(record.get("scenarios", []))
    if not scenarios or record.get("status") != "ok":
        detail = record.get("detail") or "private bus probe did not complete successfully"
        scenarios.append(
            report_mod.scenario("dbus.private-bus-probes", "environment_unavailable", detail)
        )
    return scenarios


def _dbus_probe_failure(suite: Suite, scenarios: list[dict]) -> bool:
    return bool(getattr(suite, "dbus_probes", False)) and any(
        item.get("status") != "passed" for item in scenarios
    )

RESULTS_ROOT = os.environ.get("MDMA_TEST_RESULTS", "test-results")

#: Check ids evaluated from outside this process (host-mode resources).
_EXTERNAL_CHECK_IDS = frozenset(HOST_REQUIREMENT_HINTS)


@dataclass(frozen=True)
class Evaluation:
    code: int
    scenarios: list[dict]
    checks: list[checks.CheckResult]


def evaluate_prerequisites(
    suite: Suite, controller: Controller, *, collect_all: bool = False
) -> tuple[list[checks.CheckResult], int | None]:
    """Run required checks; return (results, failure_code)."""
    results: list[checks.CheckResult] = []
    failure_code = None
    tool_ids = list(suite.required_tools)
    if controller.mode == "container":
        tool_ids += controller.requirements_for(suite.container_capabilities, ())
    else:
        tool_ids += controller.requirements_for((), suite.host_requirements)
    for check_id in tool_ids:
        result = checks.run_check(check_id, python=checks.desktop_python())
        if not result.available:
            results.append(result)
            failure_code = report_mod.EXIT_ENVIRONMENT_UNAVAILABLE
            if not collect_all:
                return results, report_mod.EXIT_ENVIRONMENT_UNAVAILABLE
            continue
        results.append(result)
    for feature_id in suite.required_features:
        result = checks.feature_check(feature_id)
        results.append(result)
        if not result.available:
            failure_code = failure_code or report_mod.EXIT_FEATURE_UNAVAILABLE
            if not collect_all:
                return results, report_mod.EXIT_FEATURE_UNAVAILABLE
    return results, failure_code


def _external_requirement_check(check_id: str) -> checks.CheckResult:
    """Probe host-mode external resources declared via environment."""
    action = HOST_REQUIREMENT_HINTS.get(check_id, "")
    missing = lambda detail: checks.CheckResult(check_id, "missing", detail, action=action)  # noqa: E731
    if check_id == "external_ssh_service":
        manifest = os.environ.get("MDMA_SSH_TEST_MANIFEST")
        if not manifest:
            return missing("MDMA_SSH_TEST_MANIFEST is not set")
        if not os.path.isfile(manifest):
            return missing(f"run manifest not found: {manifest}")
        return checks.CheckResult(check_id, "ok", manifest, action=action)
    if check_id in ("external_nfs_environment", "external_vm_environment"):
        env_name = {
            "external_nfs_environment": "MDMA_NFS_ENVIRONMENT",
            "external_vm_environment": "MDMA_VM_ENVIRONMENT",
        }[check_id]
        manifest = os.environ.get(env_name)
        if not manifest:
            return missing(f"{env_name} is not set")
        if not os.path.isfile(manifest):
            return missing(f"run manifest not found: {manifest}")
        return checks.CheckResult(check_id, "ok", manifest, action=action)
    return checks.CheckResult(check_id, "unusable", "unknown host requirement")


def _run_pytest(suite: Suite, junit_path: str, evidence_path: str | None = None) -> int:
    argv = [
        "--junitxml",
        junit_path,
        "-q",
        "--no-header",
        "-p",
        "no:cacheprovider",
        *suite.pytest_selection,
    ]
    env = dict(os.environ)
    if evidence_path:
        env["MDMA_TESTENV_EVIDENCE_FILE"] = evidence_path
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", *argv],
        check=False,
        env=env,
    )
    return completed.returncode


_EVIDENCE_FIELDS = {
    "nfs.mount-identity": ("mount", "identity", "guest_code_sha256"),
    "nfs.mount-replaced": ("status", "before", "replacement", "after", "cleanup_status"),
    "nfs.hard-outage": (
        "worker_wait", "source_claim", "worker_exit", "verify_exit", "guest_code_sha256"
    ),
    "nfs.ssh-loss": (
        "ssh_cut", "import_exit", "verify_exit", "transport", "interruption",
        "source_claim", "confirmation_withheld", "fresh_recovery", "guest_code_sha256",
    ),
    "powerloss.publication": (
        "boundary", "storage_stack", "guest_pid", "disks", "guest_code_sha256", "scenarios"
    ),
    "powerloss.target-receipt": (
        "boundary", "storage_stack", "guest_pid", "disks", "guest_code_sha256", "scenarios"
    ),
    "powerloss.local-commit": (
        "boundary", "storage_stack", "guest_pid", "disks", "guest_code_sha256", "scenarios"
    ),
    "powerloss.cleanup": (
        "status", "retained", "locks_released", "guest_identity"
    ),
}


def _powerloss_storage_errors(kind: str, details: dict) -> list[str]:
    """Validate measured mount/image evidence and its persistent-disk correlation."""
    errors = []

    def text(value: object) -> bool:
        return isinstance(value, str) and bool(value.strip())

    storage = details.get("storage_stack")
    if not isinstance(storage, dict):
        return [f"{kind} storage_stack must be a mapping"]
    for field in ("accelerator", "cache_mode"):
        if not text(storage.get(field)):
            errors.append(f"{kind} storage_stack is missing {field}")
    disks = details.get("disks")
    valid_disks = (
        isinstance(disks, list) and bool(disks)
        and all(text(disk) for disk in disks) and len(set(disks)) == len(disks)
    )
    if not valid_disks:
        errors.append(f"{kind} persistent disks must be a nonempty unique string list")
    formats = storage.get("disk_formats")
    if not isinstance(formats, dict):
        errors.append(f"{kind} disk_formats must be a mapping")
    elif valid_disks:
        if set(formats) != set(disks):
            errors.append(f"{kind} disk_formats does not match the persistent disk set")
        for disk in disks:
            if not text(formats.get(disk)):
                errors.append(f"{kind} has no verified disk format for {disk}")
    filesystem = storage.get("filesystem")
    mapping = storage.get("disk_mapping")
    if not isinstance(mapping, dict):
        errors.append(f"{kind} has no verified persistent disk mapping")
        mapping = {}
    order = mapping.get("qemu_drive_order")
    if not valid_disks or order != disks:
        errors.append(f"{kind} qemu_drive_order does not match the persistent disk order")
    mounts = mapping.get("guest_mounts")
    for name in ("target", "state"):
        measured = filesystem.get(name) if isinstance(filesystem, dict) else None
        mapped = mounts.get(name) if isinstance(mounts, dict) else None
        for label, mount in (("filesystem", measured), ("guest_mounts", mapped)):
            if not isinstance(mount, dict) or any(
                not text(mount.get(field)) for field in ("mountpoint", "source", "filesystem")
            ):
                errors.append(f"{kind} has no verified {name} {label} mapping")
        if measured != mapped:
            errors.append(f"{kind} {name} guest mount differs from measured filesystem")
    if valid_disks and order == disks and isinstance(mounts, dict):
        for name, image in (("target", "destination.qcow2"), ("state", "state.qcow2")):
            mount = mounts.get(name)
            if image not in disks:
                errors.append(f"{kind} persistent disk set is missing {image}")
            elif isinstance(mount, dict):
                device = "/dev/vd" + chr(ord("a") + disks.index(image))
                source = mount.get("source")
                if not isinstance(source, str) or not re.fullmatch(
                    re.escape(device) + r"(?:[1-9][0-9]*)?", source
                ):
                    errors.append(f"{kind} {name} source does not match its persistent QEMU disk")
    if isinstance(filesystem, dict):
        target, state = filesystem.get("target"), filesystem.get("state")
        if isinstance(target, dict) and isinstance(state, dict) and (
            target.get("source") == state.get("source")
            or target.get("mountpoint") == state.get("mountpoint")
        ):
            errors.append(f"{kind} target and state must use separate persistent mounts")
    return errors


def _required_evidence_errors(suite: Suite, records: list[dict]) -> list[str]:
    by_kind = {record.get("kind"): record.get("details", {}) for record in records}
    errors = []
    for kind in suite.required_evidence:
        details = by_kind.get(kind)
        if details is None:
            errors.append(f"required evidence record is missing: {kind}")
            continue
        fields = _EVIDENCE_FIELDS.get(kind, ())
        missing = [
            field
            for field in fields
            if field not in details or details[field] in (None, "")
        ]
        for field in ("scenarios", "disks", "storage_stack"):
            value = details.get(field)
            if field in fields and isinstance(value, (list, dict)) and not value:
                missing.append(field)
        if kind.startswith("powerloss.") and kind != "powerloss.cleanup":
            errors.extend(_powerloss_storage_errors(kind, details))
        if missing:
            errors.append(f"{kind} is missing required fields: {', '.join(missing)}")
        if kind == "powerloss.cleanup":
            status = details.get("status")
            retained = details.get("retained")
            if status not in ("complete", "retained"):
                errors.append("powerloss.cleanup has an invalid cleanup status")
            if status == "complete" and (
                details.get("locks_released") is not True or retained != []
            ):
                errors.append("powerloss.cleanup claims completion without releasing all locks")
            if status == "retained" and not retained:
                errors.append("powerloss.cleanup claims retention without retained resources")
    return errors


def _cleanup_from_evidence(suite: Suite, records: list[dict]) -> dict:
    """Expose owned guest cleanup and retention in the final suite report."""
    if suite.id != "powerloss":
        return {"status": "not_applicable", "retained": [], "actions": []}
    record = next(
        (item for item in records if item.get("kind") == "powerloss.cleanup"), None
    )
    if record is None:
        return {
            "status": "unknown",
            "retained": ["powerloss guest cleanup evidence is missing"],
            "actions": [],
        }
    details = record["details"]
    status = details.get("status")
    retained = details.get("retained")
    if status not in ("complete", "retained") or not isinstance(retained, list):
        return {
            "status": "unknown",
            "retained": ["powerloss guest cleanup evidence is malformed"],
            "actions": [],
        }
    return {
        "status": status,
        "retained": retained,
        "actions": [details.get("action", "")],
        "guest_identity": details.get("guest_identity", {}),
    }


def parse_junit(junit_path: str) -> tuple[list[dict], dict[str, int]]:
    """Parse a junit xml into scenario entries and class skip statistics."""
    scenarios: list[dict] = []
    class_totals: dict[str, list[str]] = {}
    try:
        tree = ET.parse(junit_path)
    except (OSError, ET.ParseError):
        return [], {}
    for testcase in tree.getroot().iter("testcase"):
        classname = testcase.get("classname", "")
        name = testcase.get("name", "")
        ident = f"{classname}.{name}" if classname else name
        skipped = testcase.find("skipped")
        failure = testcase.find("failure")
        if failure is None:
            failure = testcase.find("error")
        if skipped is not None:
            status = "skipped"
            detail = skipped.get("message", "")
        elif failure is not None:
            status = "failed"
            detail = (failure.get("message", "") or "")[:500]
        else:
            status = "passed"
            detail = ""
        scenarios.append(report_mod.scenario(ident, status, detail))
        class_totals.setdefault(classname, []).append(status)
    return scenarios, {cls: statuses for cls, statuses in class_totals.items()}


def _class_level_skips(scenarios: list[dict]) -> list[str]:
    """Return classnames where every member was skipped."""
    by_class: dict[str, list[str]] = {}
    for entry in scenarios:
        classname = entry["id"].rsplit(".", 1)[0]
        by_class.setdefault(classname, []).append(entry["status"])
    return sorted(
        cls
        for cls, statuses in by_class.items()
        if statuses and all(status == "skipped" for status in statuses)
    )


def evaluate_checklist(path: str) -> tuple[list[dict], dict, int | None]:
    """Evaluate a manual checklist file against stored operator results."""
    try:
        with open(path, encoding="utf-8") as stream:
            checklist = json.load(stream)
    except (OSError, ValueError) as exc:
        return (
            [report_mod.scenario(f"checklist:{path}", "failed", f"unreadable checklist: {exc}")],
            {},
            report_mod.EXIT_INCOMPLETE,
        )
    state_path = os.environ.get(
        "MDMA_CHECKLIST_STATE", os.path.join(RESULTS_ROOT, "checklist-state.json")
    )
    state = report_mod.load_checklist_state(state_path)
    scenarios: list[dict] = []
    counts = {"passed": 0, "failed": 0, "pending": 0}
    incomplete = False
    for section in checklist.get("sections", []):
        feature = section.get("feature")
        feature_available = True
        feature_detail = ""
        if feature:
            result = checks.feature_check(feature)
            feature_available = result.available
            feature_detail = result.detail
        for item in section.get("scenarios", []):
            item_id = item["id"]
            required = item.get("required", True)
            recorded = state.get(item_id, {})
            recorded_status = recorded.get("status") if isinstance(recorded, dict) else None
            if not feature_available:
                status, detail = "feature_unavailable", feature_detail
            elif recorded_status == "passed":
                status, detail = "passed", recorded.get("evidence", "")
            elif recorded_status in ("failed", "operator_skipped"):
                status, detail = recorded_status, recorded.get("evidence", "")
            else:
                status, detail = "manual_pending", item.get("title", "")
            if not required:
                # Optional scenarios are reported but never block; they also
                # never contribute to a pass claim of their own.
                pass
            elif status == "passed":
                counts["passed"] += 1
            elif status in ("failed", "operator_skipped"):
                counts["failed"] += 1
                incomplete = True
            else:
                counts["pending"] += 1
                incomplete = True
            scenarios.append(report_mod.scenario(item_id, status, detail))
    return scenarios, counts, (report_mod.EXIT_INCOMPLETE if incomplete else None)


def run_suite(
    suite_id: str,
    controller: Controller | None = None,
    results_root: str = RESULTS_ROOT,
) -> tuple[int, dict]:
    """Run one acceptance suite strictly. Returns (exit_code, report)."""
    suite = get_suite(suite_id)
    controller = controller or select_controller()
    started = report_mod.utc_now()
    run_dir = os.path.join(results_root, report_mod.new_run_id() + "-" + suite.id)
    os.makedirs(run_dir, exist_ok=True)

    # Readiness observations (e.g. the isolated D-Bus test buses) are run
    # for every outcome, so a missing feature is still reported together
    # with the private-bus evidence.
    probe_scenarios = _dbus_probe_scenarios(suite)

    # An acceptance suite MUST declare scenarios; empty runs are rejected
    # outright and can never be reported as success.
    if not suite.pytest_selection and not suite.manual_checklist:
        payload = report_mod.build_report(
            suite=suite.id,
            mode="acceptance",
            outcome_code=report_mod.EXIT_INCOMPLETE,
            controller=controller.as_dict(),
            environment={},
            scenarios=[
                report_mod.scenario(
                    "suite:" + suite.id,
                    "skipped",
                    "suite declares no scenarios; empty acceptance runs are rejected",
                )
            ],
            checks=[],
            started_at=started,
            root=os.getcwd(),
        )
        paths = report_mod.write_report(payload, run_dir)
        return report_mod.EXIT_INCOMPLETE, {**payload, "report_path": paths["json"]}

    # Host-mode external requirements are probed via environment manifests.
    original_run_check = checks.run_check

    def patched_run_check(check_id: str, **kwargs: object):
        if check_id in _EXTERNAL_CHECK_IDS:
            return _external_requirement_check(check_id)
        return original_run_check(check_id, **kwargs)

    checks.run_check = patched_run_check  # type: ignore[assignment]
    try:
        check_results, failure = evaluate_prerequisites(suite, controller)
    finally:
        checks.run_check = original_run_check  # type: ignore[assignment]

    probe_failed = _dbus_probe_failure(suite, probe_scenarios)
    if probe_failed:
        failure = report_mod.EXIT_ENVIRONMENT_UNAVAILABLE
        check_results.append(
            checks.CheckResult(
                "private_dbus_probes",
                "unavailable",
                "; ".join(
                    f"{item['id']}: {item.get('detail', '')}"
                    for item in probe_scenarios
                    if item.get("status") != "passed"
                ),
                action="install the declared D-Bus tools and rerun test-env dbus",
            )
        )

    if failure is not None:
        payload = report_mod.build_report(
            suite=suite.id,
            mode="acceptance",
            outcome_code=failure,
            controller=controller.as_dict(),
            environment=report_mod.environment_details(check_results),
            scenarios=probe_scenarios
            + [
                report_mod.scenario(
                    f"suite:{suite.id}",
                    "feature_unavailable"
                    if failure == report_mod.EXIT_FEATURE_UNAVAILABLE
                    else "environment_unavailable",
                    "; ".join(f"{r.name}: {r.detail}" for r in check_results if not r.available),
                )
            ],
            checks=[r.as_dict() for r in check_results],
            started_at=started,
            root=os.getcwd(),
        )
        payload["optional_excluded"] = list(suite.optional_excluded)
        paths = report_mod.write_report(payload, run_dir)
        return failure, {**payload, "report_path": paths["json"]}

    code = report_mod.EXIT_SUCCESS
    scenarios: list[dict] = list(probe_scenarios)
    evidence_records: list[dict] = []
    evidence_errors: list[str] = []
    if suite.manual_checklist:
        checklist_scenarios, _counts, checklist_code = evaluate_checklist(suite.manual_checklist)
        scenarios.extend(checklist_scenarios)
        if checklist_code is not None:
            code = checklist_code
    if suite.pytest_selection:
        missing = [p for p in suite.pytest_selection if not os.path.exists(p)]
        junit_path = os.path.join(run_dir, "junit.xml")
        if missing:
            scenarios.append(
                report_mod.scenario(
                    "suite:" + suite.id,
                    "feature_unavailable",
                    "required test selection is absent: " + ", ".join(missing),
                )
            )
            code = report_mod.EXIT_FEATURE_UNAVAILABLE
        else:
            evidence_path = os.path.join(run_dir, "scenario-evidence.jsonl")
            pytest_rc = _run_pytest(suite, junit_path, evidence_path)
            cases, _classes = parse_junit(junit_path)
            scenarios.extend(cases)
            evidence_records, evidence_errors = report_mod.read_evidence(evidence_path)
            evidence_errors.extend(_required_evidence_errors(suite, evidence_records))
            if evidence_errors:
                scenarios.append(
                    report_mod.scenario(
                        f"suite:{suite.id}:evidence",
                        "failed",
                        "; ".join(evidence_errors),
                    )
                )
                code = report_mod.EXIT_INCOMPLETE
            executed = [s for s in cases if s["status"] in ("passed", "failed")]
            skipped = [s for s in cases if s["status"] == "skipped"]
            class_skips = _class_level_skips(cases)
            if any(s["status"] == "failed" for s in cases):
                code = report_mod.EXIT_TEST_FAILURE
            elif pytest_rc not in (0, 1):
                # Collection errors, interruptions and usage errors never
                # count as success, even with passing XML entries present.
                scenarios.append(
                    report_mod.scenario(
                        "suite:" + suite.id,
                        "failed",
                        f"pytest ended unsuccessfully (rc={pytest_rc}); "
                        "the run is not an acceptance pass",
                    )
                )
                code = report_mod.EXIT_INCOMPLETE
            elif skipped and not suite.allow_skips:
                # EVERY skipped case fails a mandatory suite - including a
                # single skip next to passing tests in the same class.
                scenarios.append(
                    report_mod.scenario(
                        "suite:" + suite.id,
                        "skipped",
                        "mandatory suite has skipped cases: "
                        + ", ".join(s["id"] for s in skipped)
                        + (" (class-level: " + ", ".join(class_skips) + ")" if class_skips else ""),
                    )
                )
                code = report_mod.EXIT_INCOMPLETE
            elif not executed:
                scenarios.append(
                    report_mod.scenario(
                        "suite:" + suite.id,
                        "skipped",
                        "zero required cases executed",
                    )
                )
                code = report_mod.EXIT_INCOMPLETE
    payload = report_mod.build_report(
        suite=suite.id,
        mode="acceptance",
        outcome_code=code,
        controller=controller.as_dict(),
        environment=report_mod.environment_details(check_results),
        scenarios=scenarios,
        checks=[r.as_dict() for r in check_results],
        cleanup=_cleanup_from_evidence(suite, evidence_records),
        started_at=started,
        root=os.getcwd(),
    )
    payload["scenario_evidence"] = evidence_records
    payload["evidence_errors"] = evidence_errors
    payload["optional_excluded"] = list(suite.optional_excluded)
    paths = report_mod.write_report(payload, run_dir)
    return code, {**payload, "report_path": paths["json"]}


def readiness(
    suite_id: str,
    controller: Controller | None = None,
    results_root: str = RESULTS_ROOT,
) -> dict:
    """Read-only prerequisite report; never a feature acceptance result."""
    suite = get_suite(suite_id)
    controller = controller or select_controller()
    run_dir = os.path.join(results_root, report_mod.new_run_id() + "-" + suite.id)
    os.makedirs(run_dir, exist_ok=True)

    original_run_check = checks.run_check

    def patched_run_check(check_id: str, **kwargs: object):
        if check_id in _EXTERNAL_CHECK_IDS:
            return _external_requirement_check(check_id)
        return original_run_check(check_id, **kwargs)

    checks.run_check = patched_run_check  # type: ignore[assignment]
    try:
        check_results, _ = evaluate_prerequisites(suite, controller, collect_all=True)
    finally:
        checks.run_check = original_run_check  # type: ignore[assignment]

    # Readiness additionally reports the features and checklist state that
    # acceptance would require, without running any scenario. Prerequisite
    # evaluation may already have recorded a failing feature; do not list it
    # twice.
    recorded_features = {r.name for r in check_results}
    feature_results = [
        result
        for f in suite.required_features
        if (result := checks.feature_check(f)).name not in recorded_features
    ]
    checklist_scenarios: list[dict] = []
    if suite.manual_checklist and os.path.exists(suite.manual_checklist):
        checklist_scenarios, _, _ = evaluate_checklist(suite.manual_checklist)
    probe_scenarios = _dbus_probe_scenarios(suite)
    payload = report_mod.build_report(
        suite=suite.id,
        mode="readiness",
        outcome_code=report_mod.EXIT_SUCCESS,
        controller=controller.as_dict(),
        environment=report_mod.environment_details(
            check_results + feature_results,
            extra={
                "kernel": checks.kernel_release(),
                "desktop_python": checks.desktop_python(),
            },
        ),
        scenarios=probe_scenarios + checklist_scenarios,
        checks=[r.as_dict() for r in check_results + feature_results],
        root=os.getcwd(),
    )
    payload["optional_excluded"] = list(suite.optional_excluded)
    payload["note"] = (
        "readiness only: this report records prerequisites and unavailable "
        "conditions; it never establishes feature acceptance"
    )
    paths = report_mod.write_report(payload, run_dir)
    return {**payload, "report_path": paths["json"]}
