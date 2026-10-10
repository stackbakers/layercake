"""Versioned evidence reports (JSON + human summary).

Reports record revision identity, allowlisted environment details,
scenario results, interruption/cleanup status and the final outcome.
They never record secrets: only explicitly collected tool versions are
stored, and every free-text field passes through :func:`redact`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
from datetime import UTC, datetime

SCHEMA = "mdma.testenv.report"
SCHEMA_VERSION = 1
EVIDENCE_SCHEMA = "mdma.testenv.scenario-evidence"
EVIDENCE_VERSION = 1

#: Exit codes of the strict acceptance runner. Every unsuccessful
#: acceptance outcome has a distinct, nonzero code.
EXIT_SUCCESS = 0
EXIT_TEST_FAILURE = 1
EXIT_ENVIRONMENT_UNAVAILABLE = 2
EXIT_FEATURE_UNAVAILABLE = 3
EXIT_INCOMPLETE = 4

OUTCOME_KINDS = {
    EXIT_SUCCESS: "success",
    EXIT_TEST_FAILURE: "test_failure",
    EXIT_ENVIRONMENT_UNAVAILABLE: "environment_unavailable",
    EXIT_FEATURE_UNAVAILABLE: "feature_unavailable",
    EXIT_INCOMPLETE: "incomplete",
}

_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?im)^([A-Za-z0-9_]*(?:token|secret|password|passphrase|credential|api[_-]?key|private[_-]?key)[A-Za-z0-9_]*)=(.*)$"
)

_DEFAULT_REDACTED = "[REDACTED]"


def redact(text: str) -> str:
    """Remove credential-bearing material from free text."""
    if not text:
        return text
    cleaned = _PRIVATE_KEY_BLOCK.sub(_DEFAULT_REDACTED, text)
    cleaned = _SECRET_ASSIGNMENT.sub(lambda m: f"{m.group(1)}={_DEFAULT_REDACTED}", cleaned)
    return cleaned


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)


def git_revision(root: str = ".") -> dict:
    """Record tested revision and dirty-worktree state."""

    def git(argv: list[str]) -> str | None:
        try:
            result = subprocess.run(
                ["git", *argv], capture_output=True, text=True, timeout=15, check=False, cwd=root
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.stdout.strip() if result.returncode == 0 else None

    commit = git(["rev-parse", "HEAD"])
    if commit is None:
        return {"commit": None, "dirty": None, "detail": "revision unavailable (no git repository)"}
    status = git(["status", "--porcelain"])
    dirty = bool(status) if status is not None else None
    try:
        paths = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            capture_output=True,
            timeout=30,
            check=False,
            cwd=root,
        )
        digest = hashlib.sha256()
        if paths.returncode != 0:
            content_hash = None
        else:
            for raw_path in sorted(filter(None, paths.stdout.split(b"\0"))):
                path = os.path.join(root, os.fsdecode(raw_path))
                try:
                    info = os.lstat(path)
                    digest.update(raw_path + b"\0" + str(info.st_mode).encode() + b"\0")
                    if os.path.islink(path):
                        digest.update(os.fsencode(os.readlink(path)))
                    elif os.path.isfile(path):
                        with open(path, "rb") as stream:
                            while block := stream.read(1024 * 1024):
                                digest.update(block)
                    else:
                        digest.update(b"<non-regular>")
                    digest.update(b"\0")
                except OSError:
                    digest.update(b"<unreadable>\0" + raw_path + b"\0")
            content_hash = digest.hexdigest()
    except (OSError, subprocess.TimeoutExpired):
        content_hash = None
    return {"commit": commit, "dirty": dirty, "worktree_content_sha256": content_hash}


def _safe_evidence(value, key: str = ""):
    """Allowlist evidence values and omit fields whose names imply secrets."""
    if re.search(r"token|secret|password|credential|private[_-]?key", key, re.I):
        return None
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact(value)[:2000]
    if isinstance(value, (list, tuple)):
        return [_safe_evidence(item) for item in value[:200]]
    if isinstance(value, dict):
        return {
            str(name)[:100]: safe
            for name, item in value.items()
            if (safe := _safe_evidence(item, str(name))) is not None
        }
    return redact(str(value))[:2000]


def record_evidence(record_id: str, kind: str, details: dict) -> None:
    """Append one redacted, versioned scenario-evidence record for this run."""
    path = os.environ.get("MDMA_TESTENV_EVIDENCE_FILE")
    if not path:
        return
    record = {
        "schema": EVIDENCE_SCHEMA,
        "version": EVIDENCE_VERSION,
        "id": redact(record_id)[:200],
        "kind": redact(kind)[:100],
        "details": _safe_evidence(details),
    }
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, sort_keys=True) + "\n")


def read_evidence(path: str) -> tuple[list[dict], list[str]]:
    """Read and validate scenario evidence without accepting malformed records."""
    records = []
    errors = []
    if not os.path.exists(path):
        return records, []
    try:
        with open(path, encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    record = json.loads(line)
                except ValueError:
                    errors.append(f"line {line_no}: invalid JSON")
                    continue
                if (
                    record.get("schema") != EVIDENCE_SCHEMA
                    or record.get("version") != EVIDENCE_VERSION
                ):
                    errors.append(f"line {line_no}: unsupported evidence schema")
                    continue
                if (
                    not record.get("id")
                    or not record.get("kind")
                    or not isinstance(record.get("details"), dict)
                ):
                    errors.append(f"line {line_no}: id, kind and details are required")
                    continue
                records.append(record)
    except OSError as exc:
        errors.append(f"cannot read scenario evidence: {exc}")
    return records, errors


def sanitize_version(value: str | None) -> str | None:
    if value is None:
        return None
    return redact(value)[:200]


def environment_details(check_results: list, extra: dict | None = None) -> dict:
    """Build the allowlisted environment block from successful checks."""
    tools: dict[str, str] = {}
    for result in check_results:
        if result.available and result.version:
            version = sanitize_version(result.version)
            if version:
                tools[result.name] = version
    details: dict = {"tools": tools}
    if extra:
        details.update({key: redact(str(value)) for key, value in extra.items()})
    return details


def scenario(entry_id: str, status: str, detail: str = "") -> dict:
    return {"id": entry_id, "status": status, "detail": redact(detail)}


def build_report(
    *,
    suite: str,
    mode: str,
    outcome_code: int,
    controller: dict,
    environment: dict,
    scenarios: list[dict],
    checks: list[dict],
    cleanup: dict | None = None,
    started_at: str | None = None,
    root: str = ".",
) -> dict:
    counts = {
        "total": len(scenarios),
        "passed": sum(1 for s in scenarios if s["status"] == "passed"),
        "failed": sum(1 for s in scenarios if s["status"] in ("failed", "error")),
        "skipped": sum(1 for s in scenarios if s["status"] == "skipped"),
        "not_run": sum(
            1
            for s in scenarios
            if s["status"]
            in (
                "environment_unavailable",
                "feature_unavailable",
                "manual_pending",
                "operator_skipped",
            )
        ),
    }
    cleanup = cleanup or {"status": "not_applicable", "retained": [], "actions": []}
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "run_id": new_run_id(),
        "suite": suite,
        "mode": mode,  # "acceptance" | "readiness"
        "outcome": {"code": outcome_code, "kind": OUTCOME_KINDS[outcome_code]},
        "revision": git_revision(root),
        "controller": controller,
        "environment": environment,
        "scenarios": scenarios,
        "checks": checks,
        "counts": counts,
        "cleanup": cleanup,
        "started_at": started_at or utc_now(),
        "finished_at": utc_now(),
    }


def human_summary(report: dict) -> str:
    lines = [
        f"suite={report['suite']} mode={report['mode']} "
        f"outcome={report['outcome']['kind']} (code={report['outcome']['code']})",
        f"revision={report['revision'].get('commit') or 'unavailable'} "
        f"dirty={report['revision'].get('dirty')}",
        f"controller={report['controller'].get('mode', 'unspecified')}",
        f"scenarios: {report['counts']['passed']} passed, {report['counts']['failed']} failed, "
        f"{report['counts']['skipped']} skipped, {report['counts']['not_run']} not run",
        f"cleanup={report['cleanup']['status']}",
    ]
    unavailable = [c for c in report["checks"] if c["status"] != "ok"]
    if unavailable:
        lines.append("unavailable prerequisites:")
        for check in unavailable:
            line = f"  - {check['name']}: {check['status']} {check.get('detail', '')}".rstrip()
            lines.append(line)
            if check.get("action"):
                lines.append(f"    action: {check['action']}")
    excluded = report.get("optional_excluded") or []
    if excluded:
        lines.append("optional exclusions (not part of acceptance):")
        for item in excluded:
            lines.append(f"  - {item}")
    return "\n".join(lines)


def write_report(report: dict, results_dir: str) -> dict:
    """Write report.json and summary.txt; return their paths."""
    os.makedirs(results_dir, exist_ok=True)
    json_path = os.path.join(results_dir, "report.json")
    with open(json_path, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    summary_path = os.path.join(results_dir, "summary.txt")
    with open(summary_path, "w", encoding="utf-8") as stream:
        stream.write(human_summary(report) + "\n")
    return {"json": json_path, "summary": summary_path}


def load_checklist_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def store_checklist_state(path: str, state: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(state, stream, indent=2, sort_keys=True)
        stream.write("\n")
