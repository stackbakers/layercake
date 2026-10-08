"""argparse entrypoint for the mdma package.

Commands:
    mdma scan SOURCE --profile NAME [--config PATH] [--json]
    mdma import SOURCE --profile NAME --dry-run [--config PATH] [--json]

Real imports are not available in this change and fail explicitly; there is
no fallback to the historical shell implementation.

Exit codes: 0 complete selected scope, 2 invalid configuration or missing
prerequisite, 3 incomplete inventory or errors, 4 successful selected scope
with unresolved or excluded coverage, 130 interrupted.
"""

from __future__ import annotations

import argparse
import sys

import mdma
from mdma.config import ConfigError, EffectiveConfig, load_config
from mdma.planner import plan_import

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
        ("scan", "inventory SOURCE and plan destinations without any writes"),
        ("import", "plan an import; requires --dry-run in this change"),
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
                help="plan without copying (the only supported mode in this change)",
            )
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


def _run(args: argparse.Namespace) -> int:
    if args.command == "import":
        if not getattr(args, "dry_run", False):
            print(
                "error: real imports are not available in this change; "
                "use 'mdma import SOURCE --profile NAME --dry-run' to plan "
                "without copying",
                file=sys.stderr,
            )
            return EXIT_CONFIG
    try:
        cfg: EffectiveConfig = load_config(args.profile, args.config, _cli_overrides(args))
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    try:
        plan = plan_import(args.source.encode("utf-8", "surrogateescape"), cfg)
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
