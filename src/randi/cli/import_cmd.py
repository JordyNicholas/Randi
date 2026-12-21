"""`randi import` driving adapter — zero-dep artifact importers (ADR 0014)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from randi.adapters.artifact_import import pair_variants, write_jsonl_atomic
from randi.adapters.openai_evals_import import OpenAIEvalsImportAdapter
from randi.adapters.promptfoo_import import PromptfooImportAdapter
from randi.adapters.ragas_import import RagasImportAdapter
from randi.domain.errors import ContractError
from randi.domain.models import CaseResult, Split, Variant

IMPORT_HELP = (
    "Import Promptfoo, OpenAI Evals JSONL, or Ragas artifacts to CaseResult JSONL"
)
IMPORT_DESCRIPTION = (
    "Parse static Promptfoo JSON, OpenAI Evals JSONL, or Ragas JSON/JSONL/CSV "
    "artifacts into a paired CaseResult JSONL stream. No third-party eval SDKs "
    "are imported or executed. Explicit case_id is required. Import mode is "
    "for local or visible use, not a trusted holdout producer."
)
PROMPTFOO_HELP = "Import Promptfoo JSON export artifacts"
OPENAI_HELP = "Import OpenAI Evals JSONL run-log artifacts"
RAGAS_HELP = "Import Ragas JSON, JSONL, or CSV evaluation artifacts"


def configure_import_parser(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="import_command")
    promptfoo = sub.add_parser(
        "promptfoo",
        help=PROMPTFOO_HELP,
        description=PROMPTFOO_HELP,
    )
    _add_common_import_args(promptfoo)
    openai = sub.add_parser(
        "openai-evals",
        help=OPENAI_HELP,
        description=OPENAI_HELP,
    )
    _add_common_import_args(openai)
    ragas = sub.add_parser(
        "ragas",
        help=RAGAS_HELP,
        description=RAGAS_HELP,
    )
    _add_common_import_args(ragas)
    ragas.add_argument(
        "--format",
        choices=("json", "jsonl", "csv"),
        help="Artifact format (default: inferred from the file extension)",
    )
    ragas.add_argument(
        "--pass-threshold",
        type=float,
        default=0.5,
        help="Finite pass threshold in [0.0, 1.0] when passed is absent (default: 0.5)",
    )


def run_import(args: argparse.Namespace) -> int:
    command = getattr(args, "import_command", None)
    if command == "promptfoo":
        return _run_pair(args, _load_promptfoo)
    if command == "openai-evals":
        return _run_pair(args, _load_openai)
    if command == "ragas":
        return _run_pair(args, _load_ragas_from_args(args))
    print(
        "error: expected `randi import promptfoo`, `randi import openai-evals`, "
        "or `randi import ragas`",
        file=sys.stderr,
    )
    return 2


def _add_common_import_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--baseline", required=True, help="Baseline artifact path")
    parser.add_argument("--candidate", required=True, help="Candidate artifact path")
    parser.add_argument(
        "--out", required=True, help="Paired CaseResult JSONL output path"
    )
    parser.add_argument(
        "--split",
        choices=("holdout", "visible", "canary"),
        default="visible",
        help="Split assigned to every imported row (default: visible)",
    )
    parser.add_argument(
        "--slice-field",
        help=(
            "Optional record field whose string or list of strings "
            "become CaseResult.slices"
        ),
    )


def _run_pair(
    args: argparse.Namespace,
    loader: Callable[[Path, Variant, Split, str | None], tuple[CaseResult, ...]],
) -> int:
    try:
        split = _split(args.split)
        slice_field = args.slice_field
        baseline = loader(Path(args.baseline), "baseline", split, slice_field)
        candidate = loader(Path(args.candidate), "candidate", split, slice_field)
        rows = pair_variants(baseline, candidate)
        write_jsonl_atomic(Path(args.out), rows)
    except ContractError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("error: I/O failure", file=sys.stderr)
        return 2
    except (ValidationError, ValueError):
        print("error: invalid import input", file=sys.stderr)
        return 2
    return 0


def _split(value: str) -> Split:
    if value == "holdout":
        return "holdout"
    if value == "canary":
        return "canary"
    return "visible"


def _load_promptfoo(
    path: Path, variant: Variant, split: Split, slice_field: str | None
) -> tuple[CaseResult, ...]:
    return PromptfooImportAdapter(
        path, variant=variant, split=split, slice_field=slice_field
    ).load()


def _load_openai(
    path: Path, variant: Variant, split: Split, slice_field: str | None
) -> tuple[CaseResult, ...]:
    return OpenAIEvalsImportAdapter(
        path, variant=variant, split=split, slice_field=slice_field
    ).load()


def _load_ragas_from_args(
    args: argparse.Namespace,
) -> Callable[[Path, Variant, Split, str | None], tuple[CaseResult, ...]]:
    def load(
        path: Path, variant: Variant, split: Split, slice_field: str | None
    ) -> tuple[CaseResult, ...]:
        return RagasImportAdapter(
            path,
            variant=variant,
            split=split,
            slice_field=slice_field,
            artifact_format=getattr(args, "format", None),
            pass_threshold=float(getattr(args, "pass_threshold", 0.5)),
        ).load()

    return load
