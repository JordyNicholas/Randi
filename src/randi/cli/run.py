"""`randi run` driving adapter — trusted holdout execution (M3)."""

from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

from pydantic import ValidationError

from randi.adapters.deepeval_ids import require_stable_case_id
from randi.adapters.deepeval_run import DeepEvalRunAdapter
from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.json_scorer import JsonExactScorer
from randi.adapters.sqlite_cache import NullCache, SqliteCache
from randi.adapters.subprocess_runner import SubprocessAppRunner
from randi.application.orchestrator import require_max_workers, run_trusted
from randi.cli.exits import reject_inconclusive_flag_conflict
from randi.cli.github_event import enforce_fork_policy
from randi.cli.github_report import add_github_report_arguments, emit_report
from randi.cli.inspection import add_inspection_arguments, inspect_from_args
from randi.domain.errors import ContractError
from randi.domain.models import Policy
from randi.ports import ResultCache, Scorer

RUN_HELP = "Run baseline and candidate on a sealed holdout vault (trusted execution)"
RUN_DESCRIPTION = (
    "Execute baseline and candidate commands on sealed vault cases in an isolated "
    "subprocess (shell=False, scrubbed environment), score structured JSON output, "
    "optionally cache CaseResult metadata by immutable digests, inspect the change, "
    "and emit a GateReport. Raw holdout text and raw candidate output are never "
    "written to reports. Commands are argv lists (split with shlex), never a shell. "
    "`--scorer deepeval` uses DeepEvalRunAdapter (optional `deepeval` install; "
    "not a core runtime dependency)."
)


def configure_run_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--vault", required=True, help="Sealed cases JSONL path")
    parser.add_argument(
        "--query-state",
        help="SQLite path for the monotonic holdout query counter",
    )
    parser.add_argument(
        "--max-queries",
        type=int,
        help="Fail closed when the query counter would exceed this budget",
    )
    parser.add_argument(
        "--baseline",
        required=True,
        help=(
            "Baseline command string (shlex-split into argv; not executed by a shell)"
        ),
    )
    parser.add_argument(
        "--candidate",
        required=True,
        help=(
            "Candidate command string (shlex-split into argv; not executed by a shell)"
        ),
    )
    parser.add_argument("--k", type=int, default=1, help="Trials per case (default: 1)")
    parser.add_argument(
        "--max-workers",
        type=int,
        default=1,
        help="Bounded worker pool size (1..32, default: 1)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Per-invocation timeout in seconds (default: 30)",
    )
    parser.add_argument(
        "--max-output-bytes",
        type=int,
        default=1_048_576,
        help="Per-stream stdout/stderr byte cap (default: 1048576)",
    )
    parser.add_argument(
        "--cache",
        help="SQLite ResultCache path (omit to disable caching)",
    )
    parser.add_argument(
        "--pass-env",
        default="",
        help="Comma-separated extra parent env names to copy (non-secret only)",
    )
    parser.add_argument(
        "--set-env",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="Set a non-secret environment variable in the child (repeatable)",
    )
    parser.add_argument("--config", help="Optional gate.toml policy file")
    parser.add_argument(
        "--format",
        choices=("markdown", "json", "github"),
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
        "--scorer",
        choices=("json-exact", "deepeval"),
        default="json-exact",
        help=(
            "Scorer used after isolated AppRunner execution (default: json-exact). "
            "`deepeval` selects DeepEvalRunAdapter: install the optional `deepeval` "
            "package separately (`pip install deepeval`); it is never a core "
            "runtime dependency. Missing deepeval raises ContractError (exit 2). "
            "Tests inject metric callables so they stay token-free."
        ),
    )
    add_inspection_arguments(parser)
    add_github_report_arguments(parser)


def run_run(args: argparse.Namespace) -> int:
    conflict = reject_inconclusive_flag_conflict(args)
    if conflict is not None:
        return conflict
    try:
        enforce_fork_policy(args, required=False)
        policy = (
            Policy.load(Path(args.config), root=Path(args.config).resolve().parent)
            if args.config
            else Policy()
        )
        vault_path = Path(args.vault)
        state_path = (
            Path(args.query_state)
            if args.query_state
            else Path(str(vault_path) + ".queries.sqlite")
        )
        vault = JsonlHoldoutVault(
            vault_path,
            state_path,
            max_queries=args.max_queries,
        )
        runner = SubprocessAppRunner(
            timeout_seconds=args.timeout,
            max_output_bytes=args.max_output_bytes,
            extra_allowlist=_parse_pass_env(args.pass_env),
            extra_env=_parse_set_env(args.set_env),
        )
        cache: ResultCache = (
            SqliteCache(Path(args.cache)) if args.cache else NullCache()
        )
        findings = inspect_from_args(args, policy)
        scorer = _build_scorer(args.scorer)
        if args.scorer == "deepeval":
            for case in vault.load_cases():
                require_stable_case_id(case.case_id)
        report = run_trusted(
            vault=vault,
            runner=runner,
            scorer=scorer,
            cache=cache,
            baseline_argv=_split_command(args.baseline, what="baseline"),
            candidate_argv=_split_command(args.candidate, what="candidate"),
            k=args.k,
            policy=policy,
            tamper_findings=findings,
            max_workers=require_max_workers(args.max_workers),
        )
        return emit_report(args, report)
    except (ContractError, ValidationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _build_scorer(name: str) -> Scorer:
    if name == "deepeval":
        return DeepEvalRunAdapter()
    return JsonExactScorer()


def _split_command(command: str, *, what: str) -> list[str]:
    try:
        parts = shlex.split(command, posix=True)
    except ValueError as exc:
        raise ContractError(f"invalid {what} command") from exc
    if not parts:
        raise ContractError(f"{what} command must be a non-empty argv list")
    return parts


def _parse_pass_env(raw: str) -> tuple[str, ...]:
    if not raw.strip():
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _parse_set_env(items: list[str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ContractError("--set-env must be NAME=VALUE")
        name, value = item.split("=", 1)
        if not name:
            raise ContractError("invalid environment variable name")
        env[name] = value
    return env
