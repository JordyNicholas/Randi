"""`randi compare` driving adapter."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from randi.adapters.deepeval_import import DeepEvalImportAdapter
from randi.adapters.json_reporter import JsonReporter
from randi.adapters.jsonl import JsonlSource
from randi.adapters.markdown import MarkdownReporter
from randi.cli.exits import exit_status, reject_inconclusive_flag_conflict
from randi.cli.inspection import add_inspection_arguments, inspect_from_args
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.models import (
    CaseResult,
    PairedDataset,
    Policy,
    Variant,
)

COMPARE_HELP = "Compare baseline vs candidate eval JSONL (local or visible runs)"
COMPARE_DESCRIPTION = (
    "Compare two already-produced eval result files and emit a GateReport. "
    "randi compare is for local or visible runs; trusted holdout execution "
    "uses `randi run`. A JSONL file produced inside a PR is not a trusted "
    "holdout path. Optional --diff / --changed-files inspect protected paths "
    "and keyed vault fingerprints without printing holdout text."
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
    add_inspection_arguments(parser)
    parser.add_argument(
        "--source-format",
        choices=("jsonl", "deepeval"),
        default="jsonl",
        help="Eval result source format (default: jsonl)",
    )


def run_compare(args: argparse.Namespace) -> int:
    conflict = reject_inconclusive_flag_conflict(args)
    if conflict is not None:
        return conflict
    try:
        policy = (
            Policy.load(Path(args.config), root=Path(args.config).resolve().parent)
            if args.config
            else Policy()
        )
        baseline = _load_results(
            Path(args.baseline), variant="baseline", source_format=args.source_format
        )
        candidate = _load_results(
            Path(args.candidate),
            variant="candidate",
            source_format=args.source_format,
        )
        dataset = PairedDataset(results=(*baseline, *candidate))
        findings = inspect_from_args(args, policy)
        report = evaluate(
            dataset,
            policy=policy,
            tamper_findings=findings,
            source=args.source_format,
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
    return exit_status(
        report.decision, strict=args.strict, allow_inconclusive=args.allow_inconclusive
    )


def _load_results(
    path: Path, *, variant: Variant, source_format: str
) -> tuple[CaseResult, ...]:
    if source_format == "deepeval":
        return DeepEvalImportAdapter(path, variant=variant).load()
    return JsonlSource(path, variant=variant).load()
