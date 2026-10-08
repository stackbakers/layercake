"""argparse entrypoint for the mdma package.

Commands:
    mdma scan SOURCE --profile NAME [--config PATH] [--json]
    mdma import SOURCE --profile NAME [--dry-run] [--config PATH] [--json]
    mdma status JOB_ID [--json]
    mdma resume JOB_ID [--json]

Real imports use the verified local backend; there is no fallback to the
historical shell implementation.

Exit codes: 0 complete selected scope, 2 invalid configuration or missing
prerequisite, 3 incomplete import or inventory errors, 4 completed selected
scope with unresolved or excluded coverage, 130 interrupted.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import mdma
from mdma.config import ConfigError, EffectiveConfig, load_config
from mdma.jobs import (
    JobError,
    create_job,
    job_source_root,
    job_status,
    job_target_root,
    resume_job,
)
from mdma.local_target import diagnose_local_target, initialize_local_target
from mdma.planner import plan_import
from mdma.source_claim import SourceBusyError, claim_source
from mdma.state import StateError, StateStore
from mdma.targets import LocalTargetBackend, TargetError

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_ERROR = 3
EXIT_COVERAGE = 4
EXIT_INTERRUPTED = 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mdma",
        description=(
            "Manage Digital Media Assets: read-only discovery and deterministic "
            "import planning. Real imports are provided by a later change."
        ),
    )
    parser.add_argument("--version", action="version", version=f"mdma {mdma.__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("init-target", "initialize a local target and run owned write probes"),
        ("doctor", "inspect a local target without modifying it"),
    ):
        command = sub.add_parser(name, help=help_text, description=help_text)
        command.add_argument("target", help="existing local target directory")
        command.add_argument("--json", action="store_true", help="emit versioned JSON")

    for name, help_text in (
        ("scan", "inventory SOURCE and plan destinations without any writes"),
        ("import", "verify and import selected files, or plan with --dry-run"),
    ):
        cmd = sub.add_parser(name, help=help_text, description=help_text)
        cmd.add_argument("source", help="source root to inventory")
        cmd.add_argument(
            "--profile",
            required=True,
            help="profile name from the mdma TOML configuration",
        )
        cmd.add_argument("--config", default=None, help="explicit configuration file path")
        cmd.add_argument("--json", action="store_true", help="emit the versioned JSON plan")
        cmd.add_argument(
            "--target",
            default=None,
            help="override target root from the profile (CLI value wins)",
        )
        cmd.add_argument(
            "--template",
            default=None,
            help="override the naming template from the profile (CLI value wins)",
        )
        if name == "import":
            cmd.add_argument(
                "--dry-run",
                action="store_true",
                help="plan without copying or creating persistent import state",
            )
    for name, help_text in (
        ("status", "show historical journal status for an import job"),
        ("resume", "resume an import from its saved plan"),
    ):
        cmd = sub.add_parser(name, help=help_text, description=help_text)
        cmd.add_argument("job_id", help="import job UUID")
        cmd.add_argument("--json", action="store_true", help="emit versioned JSON")
    return parser


def _cli_overrides(args: argparse.Namespace) -> dict:
    overrides: dict = {}
    if args.target is not None:
        overrides["target"] = {"root": args.target}
    if args.template is not None:
        overrides["naming"] = {"template": args.template}
    return overrides


def _human_report(plan) -> None:
    src = plan.source.root.decode("utf-8", "backslashreplace")
    tgt = plan.effective_configuration["target"]
    print(f"source: {src} (key {plan.source.source_key})")
    print(f"target: {tgt['kind']} {tgt['root'] or tgt['export'] or '(unset)'}")
    counts: dict[str, int] = {}
    for entry in plan.entries:
        counts[entry.classification] = counts.get(entry.classification, 0) + 1
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "empty"
    print(f"inventory: {summary}")
    selected = sum(1 for m in plan.mappings if m.role in ("media", "sidecar", "fallback"))
    print(f"selected-media coverage: {selected} file(s) planned")
    # Whole-card coverage requires a complete inventory AND no entry that is
    # not accounted for as selected media/sidecar: unknown, unsupported,
    # excluded, unreadable, symlink and mount-boundary entries each block
    # the claim.
    unaccounted = {
        "unknown",
        "unsupported",
        "excluded",
        "unreadable",
        "symlink",
        "mount",
    }
    if plan.complete and not any(e.classification in unaccounted for e in plan.entries):
        print("whole-card coverage: complete")
    else:
        print("whole-card coverage: NOT claimable (see issues)")
    for group in plan.groups:
        for member in group.members:
            display = member.decode("utf-8", "backslashreplace")
            mapping = next(m for m in plan.mappings if m.source_rel == member)
            dest = (
                mapping.dest_rel.decode("utf-8", "backslashreplace")
                if mapping.dest_rel
                else "(error)"
            )
            marker = ""
            if mapping.status == "pending-target-check":
                marker = " [target checks pending]"
            elif mapping.status == "identical-exists":
                marker = " [identical content already at target]"
            elif mapping.status == "collision-suffixed":
                marker = " [collision suffix]"
            time_info = ""
            if group.base_time:
                time_info = f" taken={group.base_time.value_iso}"
                if group.base_time.uncertainty:
                    time_info += f" ({group.base_time.uncertainty})"
            print(f"  {display} -> {dest}{marker}{time_info}")
    if plan.issues:
        print("issues:")
        for issue in plan.issues:
            path = ""
            if issue.path is not None:
                path = f" [{issue.path.decode('utf-8', 'backslashreplace')}]"
            print(f"  {issue.severity}: {issue.code}: {issue.message}{path}")


def _classify_exit(plan) -> int:
    if not plan.complete or any(i.severity == "error" for i in plan.issues):
        return EXIT_ERROR
    flagged_entries = any(
        e.classification in ("unknown", "unsupported", "excluded", "symlink", "mount")
        for e in plan.entries
    )
    unresolved = (
        any(i.severity in ("warning", "pending") for i in plan.issues)
        or any(m.status != "planned" for m in plan.mappings)
        or flagged_entries
    )
    return EXIT_COVERAGE if unresolved else EXIT_OK


def _emit_json(value: dict) -> None:
    sys.stdout.buffer.write(
        (json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode("utf-8")
    )
    sys.stdout.buffer.flush()


def _import_exit(result) -> int:
    if result.status != "completed":
        return EXIT_ERROR
    return EXIT_OK if result.whole_card_covered else EXIT_COVERAGE


def _report_job_result(result, json_output: bool) -> int:
    if json_output:
        _emit_json(result.to_json())
    else:
        print(f"job: {result.job_id}")
        print(f"status: {result.status}")
        print(
            f"selected media: {result.selected_media_confirmed}/"
            f"{result.selected_media_total} confirmed"
        )
        print(f"groups: {result.confirmed_groups}/{result.total_groups} confirmed")
        coverage = "complete" if result.whole_card_covered else "NOT claimable"
        print(f"whole-card coverage: {coverage}")
        if result.last_verified_at:
            print(f"last verified: {result.last_verified_at}")
        for event in result.progress_events:
            print(
                f"progress[{event['sequence']}]: {event['phase']} "
                f"files={event['files_completed']}/{event['files_total']} "
                f"verified_bytes={event['verified_bytes']}"
            )
        if result.issues:
            print("issues:")
            for issue in result.issues:
                print(f"  {issue}")
    return _import_exit(result)


def _run(args: argparse.Namespace) -> int:
    if args.command in ("init-target", "doctor"):
        try:
            result = (
                initialize_local_target(args.target)
                if args.command == "init-target"
                else diagnose_local_target(args.target)
            )
        except (OSError, TargetError) as exc:
            print(f"target error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        if args.json:
            sys.stdout.buffer.write(
                (json.dumps(result.to_json(), sort_keys=True, indent=2) + "\n").encode("utf-8")
            )
            sys.stdout.buffer.flush()
        else:
            state = "initialized" if result.initialized else "not initialized"
            print(f"target: {os.fsdecode(result.root)} ({state})")
            print(f"filesystem: {result.filesystem_type}")
            if result.target_uuid:
                print(f"target UUID: {result.target_uuid}")
            print(
                "capabilities: "
                f"hardlinks={result.hardlinks}, file_fsync={result.file_fsync}, "
                f"directory_fsync={result.directory_fsync}"
            )
        return EXIT_OK

    if args.command == "status":
        try:
            result = job_status(StateStore(), args.job_id)
        except (JobError, StateError, OSError) as exc:
            print(f"job status error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        if args.json:
            _emit_json(result)
        else:
            print(f"job: {result['job_id']}")
            print(f"status: {result['status']} (historical; no media was re-read)")
            print(f"created: {result['created_at']}")
            print(f"updated: {result['updated_at']}")
            if result["last_verified_at"]:
                print(f"last verified: {result['last_verified_at']}")
            print(f"groups: {result['groups']}")
            print(f"entries: {result['entries']}")
        return EXIT_OK

    if args.command == "resume":
        store = StateStore()
        try:
            source_root = job_source_root(store, args.job_id)
            target_root = job_target_root(store, args.job_id)
            with claim_source(source_root):
                result = resume_job(
                    store,
                    LocalTargetBackend(target_root),
                    args.job_id,
                )
        except SourceBusyError as exc:
            print(f"source busy: {exc}", file=sys.stderr)
            return EXIT_ERROR
        except (JobError, StateError, TargetError, OSError, ValueError) as exc:
            print(f"resume error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        return _report_job_result(result, args.json)

    try:
        cfg: EffectiveConfig = load_config(args.profile, args.config, _cli_overrides(args))
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    source_root = args.source.encode("utf-8", "surrogateescape")
    if args.command == "import" and not args.dry_run:
        try:
            with claim_source(source_root):
                plan = plan_import(source_root, cfg)
                if cfg.target.kind != "local" or not cfg.target.root:
                    raise JobError("real imports require a configured local target root")
                backend = LocalTargetBackend(cfg.target.root)
                store = StateStore()
                job_id = create_job(store, backend, plan)
                result = resume_job(store, backend, job_id)
        except SourceBusyError as exc:
            print(f"source busy: {exc}", file=sys.stderr)
            return EXIT_ERROR
        except (ConfigError, JobError, StateError, TargetError, OSError, ValueError) as exc:
            print(f"import error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        return _report_job_result(result, args.json)

    try:
        plan = plan_import(source_root, cfg)
    except ValueError as exc:
        print(f"planning error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED

    if args.json:
        sys.stdout.buffer.write(plan.to_json_bytes())
        sys.stdout.buffer.flush()
    else:
        _human_report(plan)
    return _classify_exit(plan)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
