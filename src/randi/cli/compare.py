"""`randi compare` driving adapter."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from randi.adapters.deepeval_import import DeepEvalImportAdapter
from randi.adapters.inspector import DiffInspector, load_changed_paths
from randi.adapters.json_reporter import JsonReporter
from randi.adapters.jsonl import JsonlSource
from randi.adapters.markdown import MarkdownReporter
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.fingerprints import (
    DEFAULT_HMAC_KEY_ENV,
    VaultFingerprints,
    load_hmac_key_from_env,
)
from randi.domain.models import (
    CaseResult,
    Decision,
    PairedDataset,
    Policy,
    TamperFinding,
    Variant,
)
from randi.domain.paths import read_text_limited

COMPARE_HELP = "Compare baseline vs candidate eval JSONL (local or visible runs)"
COMPARE_DESCRIPTION = (
    "Compare two already-produced eval result files and emit a GateReport. "
    "randi compare is for local or visible runs; trusted holdout execution "
    "is v0.2. A JSONL file produced inside a PR is not a trusted holdout path. "
    "Optional --diff / --changed-files inspect protected paths and keyed "
    "vault fingerprints without printing holdout text."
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
    parser.add_argument(
        "--diff",
        help="Unified diff file to inspect for protected paths and shingle leaks",
    )
    parser.add_argument(
        "--changed-files",
        help="Newline-delimited repo-relative paths (optional addition to --diff)",
    )
    parser.add_argument(
        "--fingerprints",
        help="VaultFingerprints JSON path (HMAC shingles, no raw text)",
    )
    parser.add_argument(
        "--hmac-key-env",
        default=DEFAULT_HMAC_KEY_ENV,
        help=(
            "Environment variable holding the HMAC key "
            f"(default: {DEFAULT_HMAC_KEY_ENV}). Never pass the secret itself."
        ),
    )
    parser.add_argument(
        "--source-format",
        choices=("jsonl", "deepeval"),
        default="jsonl",
        help="Eval result source format (default: jsonl)",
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
        baseline = _load_results(
            Path(args.baseline), variant="baseline", source_format=args.source_format
        )
        candidate = _load_results(
            Path(args.candidate),
            variant="candidate",
            source_format=args.source_format,
        )
        dataset = PairedDataset(results=(*baseline, *candidate))
        findings = _inspect(args, policy)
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
    return _exit_status(
        report.decision, strict=args.strict, allow_inconclusive=args.allow_inconclusive
    )


def _load_results(
    path: Path, *, variant: Variant, source_format: str
) -> tuple[CaseResult, ...]:
    if source_format == "deepeval":
        return DeepEvalImportAdapter(path, variant=variant).load()
    return JsonlSource(path, variant=variant).load()


def _inspect(args: argparse.Namespace, policy: Policy) -> tuple[TamperFinding, ...]:
    has_diff = bool(args.diff)
    has_paths = bool(args.changed_files)
    has_fps = bool(args.fingerprints)
    if has_fps and not (has_diff or has_paths):
        raise ContractError("--fingerprints requires --diff and/or --changed-files")
    if not has_diff and not has_paths:
        return ()
    diff_text = read_text_limited(Path(args.diff), what="diff") if has_diff else None
    changed_paths = load_changed_paths(Path(args.changed_files)) if has_paths else ()
    fingerprints = None
    hmac_key = None
    if has_fps:
        fingerprints = VaultFingerprints.load(Path(args.fingerprints))
        hmac_key = load_hmac_key_from_env(args.hmac_key_env)
    inspector = DiffInspector(
        policy=policy,
        diff_text=diff_text,
        changed_paths=changed_paths,
        fingerprints=fingerprints,
        hmac_key=hmac_key,
    )
    return inspector.inspect()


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
