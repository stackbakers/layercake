"""argparse entrypoint for the mdma package.

Commands:
    mdma scan SOURCE --profile NAME [--config PATH] [--json]
    mdma import SOURCE --profile NAME [--dry-run] [--config PATH] [--json]
    mdma status JOB_ID [--json]
    mdma resume JOB_ID [--json]
    mdma init-target (--profile NAME | TARGET) [--config PATH] [--json]
    mdma doctor (--profile NAME | TARGET) [--config PATH] [--json]
    mdma index-target --profile NAME [--config PATH] [--json]
    mdma verify JOB_ID [--profile NAME] [--recover-state] [--json]
    mdma eligible SOURCE --profile NAME [--config PATH] [--json]

Real imports use the verified local or ssh backend; there is no fallback and
no weakened verification.

Exit codes: 0 complete selected scope, 2 invalid configuration or missing
prerequisite, 3 incomplete import or inventory errors, 4 completed selected
scope with unresolved or excluded coverage, 130 interrupted.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import nullcontext

import mdma
from mdma.audit import (
    AuditError,
    eligible_source,
    index_target,
    verify_job,
)
from mdma.config import ConfigError, EffectiveConfig, load_config
from mdma.jobs import (
    JobError,
    create_job,
    job_saved_configuration,
    job_status,
    resume_job,
)
from mdma.nfs_worker import NfsWorkerPendingError
from mdma.planner import plan_import
from mdma.removable import DeviceError, UDisks
from mdma.source_claim import SourceBusyError, claim_device, claim_source
from mdma.sourceio import SourceChangedError, guarded_source
from mdma.ssh_target import (
    backend_for_target_values,
    backend_from_saved_config,
    diagnose_backend,
    initialize_backend,
)
from mdma.state import StateError, StateStore
from mdma.targets import LocalTargetBackend, TargetError

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_ERROR = 3
EXIT_COVERAGE = 4
EXIT_INTERRUPTED = 130


def _positive_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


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

    cmd = sub.add_parser("daemon", help="run the opt-in user session service")
    cmd.add_argument("--config", default=None, help="explicit configuration file path")
    cmd.add_argument("--concurrency", type=_positive_integer, default=1,
                     help="maximum concurrent workers (default: 1)")

    cmd = sub.add_parser("devices", help="list current UDisks removable/USB filesystems")
    cmd.add_argument("--json", action="store_true", help="emit versioned device observations")
    cmd = sub.add_parser("eject", help="regularly unmount every filesystem of a medium")
    cmd.add_argument("device", help="UDisks filesystem or drive object path")
    cmd.add_argument("--json", action="store_true", help="emit versioned removal results")

    for name, help_text in (
        ("init-target", "initialize a local or ssh target and run owned write probes"),
        ("doctor", "inspect a local or ssh target without modifying it"),
    ):
        command = sub.add_parser(name, help=help_text, description=help_text)
        command.add_argument(
            "target",
            nargs="?",
            default=None,
            help="existing local target directory (or use --profile for an ssh target)",
        )
        command.add_argument(
            "--profile",
            default=None,
            help="profile name selecting the target (required for ssh targets)",
        )
        command.add_argument("--config", default=None, help="explicit configuration file path")
        command.add_argument("--json", action="store_true", help="emit versioned JSON")

    for name, help_text in (
        ("scan", "inventory SOURCE and plan destinations without any writes"),
        ("import", "verify and import selected files, or plan with --dry-run"),
    ):
        cmd = sub.add_parser(name, help=help_text, description=help_text)
        selector = cmd.add_mutually_exclusive_group(required=True)
        selector.add_argument("source", nargs="?", help="source root to inventory")
        selector.add_argument("--device", help="UDisks filesystem or drive object path")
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

    cmd = sub.add_parser(
        "index-target",
        help="enumerate and fully hash archive content into the local content index",
        description=(
            "Read-only archive indexing: media are never renamed, modified or "
            "deleted; entries only become verification candidates."
        ),
    )
    cmd.add_argument(
        "--profile",
        required=True,
        help="profile name from the mdma TOML configuration",
    )
    cmd.add_argument("--config", default=None, help="explicit configuration file path")
    cmd.add_argument("--json", action="store_true", help="emit the versioned JSON report")
    cmd.add_argument(
        "--target",
        default=None,
        help="override target root from the profile (CLI value wins)",
    )

    cmd = sub.add_parser(
        "verify",
        help="freshly audit a job's current target bytes against recorded evidence",
        description=(
            "Read complete current destination files, compare them to recorded "
            "full hashes and the target identity, and record audit observations. "
            "Historical receipts are never rewritten."
        ),
    )
    cmd.add_argument("job_id", help="import job UUID")
    cmd.add_argument(
        "--profile",
        default=None,
        help="profile used to locate the target when local state is missing",
    )
    cmd.add_argument("--config", default=None, help="explicit configuration file path")
    cmd.add_argument(
        "--recover-state",
        action="store_true",
        help="rebuild local mappings from supported target receipts",
    )
    cmd.add_argument("--json", action="store_true", help="emit the versioned JSON report")

    cmd = sub.add_parser(
        "eligible",
        help="report current per-source deletion eligibility",
        description=(
            "Compare current full source and target hashes and durable receipt "
            "evidence. Reports an observation at check time; never deletes files."
        ),
    )
    cmd.add_argument("source", help="source root to audit")
    cmd.add_argument(
        "--profile",
        required=True,
        help="profile name from the mdma TOML configuration",
    )
    cmd.add_argument("--config", default=None, help="explicit configuration file path")
    cmd.add_argument("--json", action="store_true", help="emit the versioned JSON report")
    cmd.add_argument(
        "--target",
        default=None,
        help="override target root from the profile (CLI value wins)",
    )
    return parser


def _cli_overrides(args: argparse.Namespace) -> dict:
    overrides: dict = {}
    if getattr(args, "target", None) is not None:
        overrides["target"] = {"root": args.target}
    if getattr(args, "template", None) is not None:
        overrides["naming"] = {"template": args.template}
    return overrides


def _backend_from_cfg(cfg: EffectiveConfig):
    """Construct the backend for a resolved configuration.

    Shared by every command that opens a target so the NFS fields are always
    forwarded consistently.
    """
    return backend_for_target_values(
        cfg.target.kind,
        cfg.target.root,
        host=cfg.target.host,
        user=cfg.target.user,
        port=cfg.target.port,
        timeout_seconds=cfg.timeout_seconds,
        export=cfg.target.export,
        server_root=cfg.target.server_root,
        relative_root=cfg.target.relative_root,
    )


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


def _report_index(result, json_output: bool) -> int:
    if json_output:
        _emit_json(result)
        return EXIT_OK
    print(f"target UUID: {result['target_uuid']}")
    print(f"indexed at: {result['indexed_at']}")
    counts = result["counts"]
    print(
        f"indexed: {counts['indexed']} file(s) "
        f"(media={counts['media']}, sidecar={counts['sidecar']})"
    )
    print(f"internal namespace excluded: {result['namespace_excluded']}")
    for label in ("unstable", "unreadable", "unsupported"):
        entries = result[label]
        print(f"{label}: {len(entries)}")
        for entry in entries:
            print(f"  {entry}")
    return EXIT_OK


def _report_verify(result, json_output: bool) -> int:
    if json_output:
        _emit_json(result.to_json())
    else:
        print(f"job: {result.job_id}")
        state = "current" if result.current else "NOT confirmed by this audit"
        print(f"audit result: {state} (observed at {result.checked_at})")
        if result.recovered:
            print("state: recovered from target receipts before this audit")
        counts = result.counts()
        print(
            "observations: " + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none")
        )
        for observation in result.observations:
            source = observation.source_rel.decode("utf-8", "backslashreplace")
            if observation.status == "verified":
                print(f"  {source}: verified")
            else:
                detail = observation.detail or ""
                print(f"  {source}: {observation.status}: {detail}")
        for issue in result.issues:
            print(f"issue: {issue}")
    return EXIT_OK if result.current else EXIT_ERROR


def _report_eligible(result, json_output: bool) -> int:
    if json_output:
        _emit_json(result)
    else:
        print(f"checked at: {result['checked_at']} (observation, not a guarantee)")
        for entry in result["eligible"]:
            source = entry["source_path"]["display"]
            target = entry["target_path"]["display"] if entry["target_path"] else "(none)"
            note = (
                f" (prior failed observation: {entry['prior_failed_observation']})"
                if entry["prior_failed_observation"]
                else ""
            )
            print(f"eligible: {source} -> {target}{note}")
        for entry in result["ineligible"]:
            source = entry["source_path"]["display"]
            if entry["reasons"]:
                for reason in entry["reasons"]:
                    print(f"ineligible: {source}: {reason}")
            else:
                print(f"ineligible: {source}")
        for entry in result["unresolved"]:
            source = entry["source_path"]["display"]
            print(f"unresolved coverage: {source} ({entry['classification']})")
        coverage = "complete" if result["whole_card_covered"] else "NOT claimable"
        print(f"whole-card coverage: {coverage}")
        print("eligibility is time-bound; mdma never deletes files")
    if result["ineligible"]:
        return EXIT_ERROR
    if result["unresolved"] or not result["whole_card_covered"]:
        return EXIT_COVERAGE
    return EXIT_OK


def _run(args: argparse.Namespace) -> int:
    if args.command == "eject":
        result = UDisks().eject(args.device)
        if args.json:
            _emit_json(result)
        else:
            for filesystem in result["filesystems"]:
                print(f"{filesystem['object_path']}: {filesystem['status']} "
                      f"{filesystem.get('error', '')}")
            print(f"removal: {result['removal']['status']}")
            print("backup coverage: not checked; unknown files have not been audited")
            if result["removal"].get("error"):
                print(result["removal"]["error"])
        return EXIT_OK if result["removal"]["ready"] else EXIT_ERROR
    if args.command == "devices":
        devices = UDisks().devices()
        if args.json:
            _emit_json({"schema": "mdma.devices", "version": 1,
                        "devices": [device.to_json() for device in devices]})
        else:
            for device in devices:
                print(f"{device.object_path}: {device.label or '(unlabelled)'}")
                print(f"  reader: {device.reader} serial={device.reader_serial}")
                print(f"  medium: {device.media_generation} UUID={device.uuid}")
                print(f"  mounts: {', '.join(device.mount_points) or '(unmounted)'}")
        return EXIT_OK
    if args.command in ("init-target", "doctor"):
        try:
            if args.target is None and args.profile is None:
                raise ConfigError(f"{args.command} requires a target directory or --profile")
            if args.target is not None and args.profile is not None:
                raise ConfigError(f"{args.command} accepts either a target directory or --profile")
            if args.profile is not None:
                cfg = load_config(args.profile, args.config, {})
                if cfg.target.kind not in ("local", "ssh", "nfs") or not cfg.target.root:
                    raise ConfigError(f"{args.command} requires a configured target root")
                backend = _backend_from_cfg(cfg)
            else:
                backend = LocalTargetBackend(args.target)
            if args.command == "init-target":
                result = initialize_backend(backend)
            else:
                result = diagnose_backend(backend)
        except (OSError, TargetError, ConfigError) as exc:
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

    if args.command == "index-target":
        try:
            cfg = load_config(args.profile, args.config, _cli_overrides(args))
            if cfg.target.kind not in ("local", "ssh", "nfs") or not cfg.target.root:
                raise ConfigError("index-target requires a configured target root")
            backend = _backend_from_cfg(cfg)
            result = index_target(StateStore(), backend)
        except (ConfigError, AuditError, StateError, TargetError, OSError) as exc:
            print(f"index error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        return _report_index(result, args.json)

    if args.command == "verify":
        store = StateStore()
        try:
            if args.profile is not None:
                cfg = load_config(args.profile, args.config, {})
                if cfg.target.kind not in ("local", "ssh", "nfs") or not cfg.target.root:
                    raise ConfigError("verify requires a configured target root")
                backend = _backend_from_cfg(cfg)
            elif args.config is not None:
                raise ConfigError("verify --config requires --profile")
            else:
                try:
                    saved = job_saved_configuration(store, args.job_id)
                    target_section = saved.get("target", {})
                    if target_section.get("kind") not in ("local", "ssh", "nfs"):
                        raise JobError("saved job records an unsupported target kind")
                    timeout = saved.get("transfer", {}).get("timeout_seconds", 30.0)
                    backend = backend_from_saved_config(saved, timeout)
                except JobError:
                    raise ConfigError(
                        f"job {args.job_id!r} was not found locally; to rebuild "
                        f"mappings from target receipts, rerun with --profile NAME "
                        f"--recover-state"
                    ) from None
            result = verify_job(
                store,
                backend,
                args.job_id,
                recover_state=args.recover_state,
            )
        except (ConfigError, JobError, AuditError, StateError, TargetError, OSError) as exc:
            print(f"verify error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        return _report_verify(result, args.json)

    if args.command == "eligible":
        source_root = args.source.encode("utf-8", "surrogateescape")
        try:
            cfg = load_config(args.profile, args.config, _cli_overrides(args))
            if cfg.target.kind not in ("local", "ssh", "nfs") or not cfg.target.root:
                raise ConfigError("eligible requires a configured target root")
            backend = _backend_from_cfg(cfg)
            # Created inside the error handling: the constructor already
            # inspects the source path, and a missing card must be reported
            # instead of escaping as an unhandled OSError.
            claim = claim_source(source_root)
            with claim:
                try:
                    result = eligible_source(StateStore(), backend, source_root, cfg)
                except NfsWorkerPendingError:
                    # Even this read-only audit may leave a supervised NFS
                    # worker running; keep the source claim instead of
                    # releasing the inherited lock on unwind.
                    claim.detach()
                    raise
        except SourceBusyError as exc:
            print(f"source busy: {exc}", file=sys.stderr)
            return EXIT_ERROR
        except NfsWorkerPendingError as exc:
            print(f"eligibility error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        except (ConfigError, AuditError, StateError, TargetError, OSError, ValueError) as exc:
            print(f"eligibility error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        return _report_eligible(result, args.json)

    if args.command == "resume":
        store = StateStore()
        try:
            saved = job_saved_configuration(store, args.job_id)
            backend = backend_from_saved_config(
                saved, saved.get("transfer", {}).get("timeout_seconds", 30.0)
            )
            result = resume_job(store, backend, args.job_id)
        except SourceBusyError as exc:
            print(f"source busy: {exc}", file=sys.stderr)
            return EXIT_ERROR
        except NfsWorkerPendingError as exc:
            print(f"resume error: {exc}", file=sys.stderr)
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
            claim = getattr(args, "source_claim", None) or claim_source(source_root)
            with nullcontext() if getattr(args, "source_claim", None) else claim:
                try:
                    plan = plan_import(source_root, cfg)
                    plan.source.removable_observation = getattr(args, "removable_observation", None)
                    if cfg.target.kind not in ("local", "ssh", "nfs") or not cfg.target.root:
                        raise JobError("real imports require a configured target root")
                    backend = _backend_from_cfg(cfg)
                    store = StateStore()
                    job_id = create_job(store, backend, plan)
                    result = resume_job(store, backend, job_id, source_claim=claim)
                except NfsWorkerPendingError:
                    # Keep the source claim: a supervised worker may still hold
                    # the medium and must not be treated as stopped.
                    claim.detach()
                    raise
        except SourceBusyError as exc:
            print(f"source busy: {exc}", file=sys.stderr)
            return EXIT_ERROR
        except NfsWorkerPendingError as exc:
            print(f"import error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        except (ConfigError, JobError, StateError, TargetError, OSError, ValueError) as exc:
            print(f"import error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        return _report_job_result(result, args.json)

    try:
        claim = getattr(args, "source_claim", None) or claim_source(source_root)
        with nullcontext() if getattr(args, "source_claim", None) else claim:
            plan = plan_import(source_root, cfg)
            plan.source.removable_observation = getattr(args, "removable_observation", None)
    except SourceBusyError as exc:
        print(f"source busy: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"planning error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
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
        if args.command == "daemon":
            from mdma.service_dbus import run_daemon
            try:
                return run_daemon(args.config, concurrency=args.concurrency)
            except RuntimeError as exc:
                print(str(exc), file=sys.stderr)
                return EXIT_ERROR
        if args.command in ("scan", "import") and getattr(args, "device", None):
            adapter = UDisks()
            selected = adapter.select(args.device)
            with claim_device(selected.device_number) as claim:
                device, args.source, created = adapter.source(args.device)
                if device != selected and (
                    device.media_generation != selected.media_generation
                    or device.device_number != selected.device_number
                ):
                    raise DeviceError("medium changed while claiming source")
                args.source_claim = claim
                args.removable_observation = adapter.observation(device, args.source, created)
                with guarded_source(adapter.guard(args.removable_observation)):
                    return _run(args)
        return _run(args)
    except SourceBusyError as exc:
        print(f"source busy: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except (DeviceError, SourceChangedError) as exc:
        print(f"device error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
