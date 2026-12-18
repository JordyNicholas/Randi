"""`randi compare` driving adapter."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from randi.adapters.json_reporter import JsonReporter
from randi.adapters.jsonl import JsonlSource
from randi.adapters.markdown import MarkdownReporter
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.models import Decision, PairedDataset, Policy

COMPARE_HELP = "Compare baseline vs candidate eval JSONL (local or visible runs)"
COMPARE_DESCRIPTION = (
    "Compare two already-produced eval result files and emit a GateReport. "
    "randi compare is for local or visible runs; trusted holdout execution "
    "is v0.2. A JSONL file produced inside a PR is not a trusted holdout path."
)


def configure_compare_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--baseline", required=True, help="Baseline JSONL path")
    parser.add_argument("--candidate", required=True, help="Candidate JSONL path")
    parser.add_argument("--config", help="Optional gate.toml policy file")
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Report format (default: markdown)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Map INCONCLUSIVE exit 10 to BLOCK exit 20",
    )
    parser.add_argument(
        "--allow-inconclusive",
        action="store_true",
        help="Map INCONCLUSIVE exit 10 to APPROVE exit 0",
    )


def run_compare(args: argparse.Namespace) -> int:
    if args.strict and args.allow_inconclusive:
        print(
            "error: --strict and --allow-inconclusive cannot be combined",
            file=sys.stderr,
        )
        return 2
    try:
        policy = (
            Policy.load(Path(args.config), root=Path(args.config).resolve().parent)
            if args.config
            else Policy()
        )
        baseline = JsonlSource(Path(args.baseline), variant="baseline").load()
        candidate = JsonlSource(Path(args.candidate), variant="candidate").load()
        dataset = PairedDataset(results=(*baseline, *candidate))
        report = evaluate(
            dataset,
            policy=policy,
            source="jsonl",
        )
    except (ContractError, ValidationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    rendered = (
        JsonReporter().render(report)
        if args.format == "json"
        else MarkdownReporter().render(report)
    )
    sys.stdout.write(rendered)
    if not rendered.endswith("\n"):
        sys.stdout.write("\n")
    return _exit_status(
        report.decision, strict=args.strict, allow_inconclusive=args.allow_inconclusive
    )


def _exit_status(decision: Decision, *, strict: bool, allow_inconclusive: bool) -> int:
    if decision == "APPROVE":
        return 0
    if decision == "BLOCK":
        return 20
    if strict:
        return 20
    if allow_inconclusive:
        return 0
    return 10
