"""`randi mcp` driving adapter — stdio JSON-RPC 2.0 MCP server (M5)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from randi import __version__
from randi.adapters.jsonl import JsonlSource
from randi.adapters.mcp_stdio import McpStdioServer
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import (
    LadderParams,
    MechanismKind,
    RngKind,
    ThresholdoutParams,
    candidate_holdout_pass_rate,
    require_finite,
)
from randi.domain.errors import ContractError
from randi.domain.noise import CsprngNoise, NoiseFamily, SeededNoise
from randi.domain.paths import validate_fs_path
from randi.domain.sanitize import public_error_message

MCP_HELP = "Serve aggregate-only MCP tools over stdio or loopback HTTP"
MCP_DESCRIPTION = (
    "Start a Model Context Protocol server. Default transport is stdio "
    "(line-delimited JSON-RPC 2.0). `--transport http` binds Streamable HTTP "
    "on loopback only (127.0.0.1 or ::1). Tools return aggregates and gate "
    "decisions only: never holdout text, prompts, expected or actual outputs, "
    "per-case scores, or holdout case identifiers. Operator binds --config, "
    "--vault, --budget-db, --mechanism, and holdout inputs at process start. "
    "MCP callers cannot override vault paths, runner commands, or the budget "
    "database."
)


def configure_mcp_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback bind address for --transport http (127.0.0.1 or ::1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="TCP port for --transport http (0..65535; 0 = ephemeral)",
    )
    parser.add_argument(
        "--allowed-origin",
        action="append",
        default=[],
        metavar="ORIGIN",
        help="Exact Origin allowlist entry for HTTP CSRF defense (repeatable)",
    )
    parser.add_argument(
        "--budget-db",
        required=True,
        help="SQLite path for the adaptive query budget ledger",
    )
    parser.add_argument(
        "--mechanism",
        required=True,
        choices=("thresholdout", "ladder"),
        help="Adaptive release mechanism (bound at startup)",
    )
    parser.add_argument(
        "--max-budget",
        required=True,
        type=int,
        help="Holdout release budget (integer >= 1); fail-closed at 0",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.0,
        help="Thresholdout T (default: 0). Ignored for ladder",
    )
    parser.add_argument(
        "--sigma",
        type=float,
        default=0.0,
        help="Thresholdout noise scale sigma (default: 0). Ignored for ladder",
    )
    parser.add_argument(
        "--noise",
        choices=("laplace", "gaussian"),
        default="laplace",
        help="Thresholdout noise family (default: laplace)",
    )
    parser.add_argument(
        "--eta",
        type=float,
        help="Ladder step eta (required for --mechanism ladder)",
    )
    parser.add_argument(
        "--rng",
        choices=("seeded", "csprng"),
        default="csprng",
        help="Noise source: CSPRNG (default) or seeded Random for tests",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Seed for --rng seeded (default: 42). Ignored for csprng",
    )
    parser.add_argument(
        "--holdout-score",
        type=float,
        help="Operator-bound holdout aggregate (MCP callers cannot set this)",
    )
    parser.add_argument(
        "--holdout-results",
        help="JSONL CaseResult path; holdout candidate pass_rate is computed at start",
    )
    parser.add_argument(
        "--config",
        help="Optional gate.toml (bound at startup; not overridable via MCP)",
    )
    parser.add_argument(
        "--vault",
        help="Optional vault path bound at startup (not accepted as a tool argument)",
    )


_PUBLIC_STARTUP_MESSAGES: frozenset[str] = frozenset(
    {
        "max_budget must be >= 1",
        "--eta is only valid with --mechanism ladder",
        "--eta is required with --mechanism ladder",
        "exactly one of --holdout-score or --holdout-results is required",
        "cannot load holdout results",
        "path contains a null byte",
        "holdout aggregate is unavailable",
        "threshold must be a finite number",
        "sigma must be a finite number",
        "eta must be a finite number",
        "holdout_score must be a finite number",
        "threshold exceeds bounds",
        "sigma exceeds bounds",
        "eta exceeds bounds",
        "holdout_score exceeds bounds",
        "cannot initialize budget",
        "cannot read budget",
        "cannot update budget",
        "cannot open budget",
        "cannot use budget",
        "budget schema mismatch",
        "budget state is missing",
        "budget mechanism mismatch",
        "invalid request",
        "budget exhausted",
        "internal error",
        "host must be loopback",
        "invalid port",
        "invalid allowed origin",
    }
)


def run_mcp(args: argparse.Namespace) -> int:
    try:
        transport = getattr(args, "transport", "stdio") or "stdio"
        if transport == "http":
            from randi.adapters.mcp_http import (
                serve_mcp_http,
                validate_allowed_origin,
                validate_bind_host,
                validate_port,
            )

            host = getattr(args, "host", "127.0.0.1")
            port = getattr(args, "port", 8765)
            origins = tuple(getattr(args, "allowed_origin", None) or ())
            validate_bind_host(host)
            validate_port(port)
            for origin in origins:
                validate_allowed_origin(origin)
            server = build_mcp_server(args)
            return serve_mcp_http(server, host=host, port=port, allowed_origins=origins)
        server = build_mcp_server(args)
        return server.serve(sys.stdin.buffer, sys.stdout.buffer)
    except Exception as exc:
        print(_startup_error(exc), file=sys.stderr)
        return 2


def _startup_error(exc: BaseException) -> str:
    """Operator-facing stderr: closed allowlist, never paths or exception types."""
    if isinstance(exc, (ContractError, ValueError)):
        text = str(exc)
        if text in _PUBLIC_STARTUP_MESSAGES:
            return f"error: {text}"
    return f"error: {public_error_message(exc)}"


def build_mcp_server(args: argparse.Namespace) -> McpStdioServer:
    mechanism = MechanismKind(args.mechanism)
    if isinstance(args.max_budget, bool) or args.max_budget < 1:
        raise ContractError("max_budget must be >= 1")
    holdout_score = _bound_holdout_score(args)
    thresholdout: ThresholdoutParams | None = None
    ladder: LadderParams | None = None
    if mechanism is MechanismKind.THRESHOLDOUT:
        if args.eta is not None:
            raise ContractError("--eta is only valid with --mechanism ladder")
        thresholdout = ThresholdoutParams(
            threshold=require_finite(args.threshold, what="threshold"),
            sigma=require_finite(args.sigma, what="sigma"),
            noise_family=NoiseFamily(args.noise),
        )
    else:
        if args.eta is None:
            raise ContractError("--eta is required with --mechanism ladder")
        ladder = LadderParams(eta=require_finite(args.eta, what="eta"))
    rng_kind = RngKind(args.rng)
    noise = CsprngNoise() if rng_kind is RngKind.CSPRNG else SeededNoise(seed=args.seed)
    budget_db = validate_fs_path(Path(args.budget_db))
    if args.config:
        validate_fs_path(Path(args.config))
    if args.vault:
        validate_fs_path(Path(args.vault))
    ledger = SqliteBudgetLedger(
        budget_db,
        max_budget=args.max_budget,
        mechanism=mechanism,
    )
    return McpStdioServer(
        ledger=ledger,
        holdout_score=holdout_score,
        mechanism=mechanism,
        thresholdout=thresholdout,
        ladder=ladder,
        noise=noise,
        server_version=__version__,
    )


def _bound_holdout_score(args: argparse.Namespace) -> float:
    has_score = args.holdout_score is not None
    has_results = bool(args.holdout_results)
    if has_score == has_results:
        raise ContractError(
            "exactly one of --holdout-score or --holdout-results is required"
        )
    if has_score:
        return require_finite(float(args.holdout_score), what="holdout_score")
    path = validate_fs_path(Path(args.holdout_results))
    try:
        rows = JsonlSource(path).load()
    except ContractError as exc:
        raise ContractError("cannot load holdout results") from exc
    return candidate_holdout_pass_rate(rows)
