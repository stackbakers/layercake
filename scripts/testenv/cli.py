"""Command line interface for the test environment tooling.

Usage (wired through the Makefile)::

    PYTHONPATH=scripts python -m testenv.cli readiness <suite>
    PYTHONPATH=scripts python -m testenv.cli run <suite> [--controller MODE]
"""

from __future__ import annotations

import argparse
import json
import sys

from . import runner
from .controller import select_controller
from .registry import SUITES


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="testenv", description="mdma test environment tooling")
    sub = parser.add_subparsers(dest="command", required=True)

    readiness = sub.add_parser("readiness", help="read-only prerequisite report (never acceptance)")
    readiness.add_argument("suite", choices=sorted(SUITES))
    readiness.add_argument("--controller", default=None, choices=("host", "container"))
    readiness.add_argument("--json", action="store_true", help="print the JSON report")

    run = sub.add_parser("run", help="run one acceptance suite strictly")
    run.add_argument("suite", choices=sorted(SUITES))
    run.add_argument("--controller", default=None, choices=("host", "container"))
    run.add_argument("--json", action="store_true", help="print the JSON report")

    checklist = sub.add_parser("checklist", help="record manual desktop scenario results")
    checklist.add_argument("scenario", help="scenario id from infra/desktop/checklist.json")
    checklist.add_argument("status", choices=("passed", "failed", "operator_skipped"))
    checklist.add_argument("--evidence", default="", help="sanitized evidence reference")
    checklist.add_argument("--state", default=None, help="checklist state file")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "checklist":
        return _record_checklist(args)
    controller = select_controller(args.controller)
    if args.command == "readiness":
        result = runner.readiness(args.suite, controller)
        _emit(result, args.json)
        print(result.get("note", ""))
        return 0
    code, result = runner.run_suite(args.suite, controller)
    _emit(result, args.json)
    summary = result.get("report_path")
    if summary and not args.json:
        print(f"report: {summary}")
    return code


def _emit(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        from .report import human_summary

        print(human_summary(result))


def _record_checklist(args) -> int:
    from . import report as report_mod

    state_path = args.state or __import__("os").environ.get(
        "MDMA_CHECKLIST_STATE",
        __import__("os").path.join(runner.RESULTS_ROOT, "checklist-state.json"),
    )
    state = report_mod.load_checklist_state(state_path)
    state[args.scenario] = {"status": args.status, "evidence": args.evidence}
    report_mod.store_checklist_state(state_path, state)
    print(f"recorded {args.scenario}={args.status} in {state_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
