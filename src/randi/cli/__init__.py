"""Command-line interface for Randi."""

from __future__ import annotations

import argparse
import sys

from randi import __version__
from randi.cli.compare import (
    COMPARE_DESCRIPTION,
    COMPARE_HELP,
    configure_compare_parser,
    run_compare,
)
from randi.cli.fingerprint import (
    FINGERPRINT_DESCRIPTION,
    FINGERPRINT_HELP,
    configure_fingerprint_parser,
    run_fingerprint,
)
from randi.cli.github_event import (
    CHECK_GITHUB_EVENT_DESCRIPTION,
    CHECK_GITHUB_EVENT_HELP,
    configure_github_event_parser,
    run_check_github_event,
)
from randi.cli.github_exit import (
    GITHUB_EXIT_DESCRIPTION,
    GITHUB_EXIT_HELP,
    configure_github_exit_parser,
    run_github_exit,
)
from randi.cli.import_cmd import (
    IMPORT_DESCRIPTION,
    IMPORT_HELP,
    configure_import_parser,
    run_import,
)
from randi.cli.mcp import (
    MCP_DESCRIPTION,
    MCP_HELP,
    configure_mcp_parser,
    run_mcp,
)
from randi.cli.run import (
    RUN_DESCRIPTION,
    RUN_HELP,
    configure_run_parser,
    run_run,
)
from randi.cli.vault import (
    VAULT_DESCRIPTION,
    VAULT_HELP,
    configure_vault_parser,
    run_vault,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="randi",
        description=(
            "Anti-Goodhart promotion gate for LLM apps. Compares baseline "
            "and candidate evaluations and returns APPROVE, INCONCLUSIVE, "
            "or BLOCK. Use `randi run` for trusted holdout execution; "
            "`randi compare` is for local or visible runs; `randi mcp` serves "
            "aggregate-only tools over stdio or loopback HTTP."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")
    compare = subparsers.add_parser(
        "compare",
        help=COMPARE_HELP,
        description=COMPARE_DESCRIPTION,
    )
    configure_compare_parser(compare)
    fingerprint = subparsers.add_parser(
        "fingerprint",
        help=FINGERPRINT_HELP,
        description=FINGERPRINT_DESCRIPTION,
    )
    configure_fingerprint_parser(fingerprint)
    run = subparsers.add_parser(
        "run",
        help=RUN_HELP,
        description=RUN_DESCRIPTION,
    )
    configure_run_parser(run)
    github_event = subparsers.add_parser(
        "check-github-event",
        help=CHECK_GITHUB_EVENT_HELP,
        description=CHECK_GITHUB_EVENT_DESCRIPTION,
    )
    configure_github_event_parser(github_event)
    github_exit = subparsers.add_parser(
        "github-exit",
        help=GITHUB_EXIT_HELP,
        description=GITHUB_EXIT_DESCRIPTION,
    )
    configure_github_exit_parser(github_exit)
    mcp = subparsers.add_parser(
        "mcp",
        help=MCP_HELP,
        description=MCP_DESCRIPTION,
    )
    configure_mcp_parser(mcp)
    vault = subparsers.add_parser(
        "vault",
        help=VAULT_HELP,
        description=VAULT_DESCRIPTION,
    )
    configure_vault_parser(vault)
    import_parser = subparsers.add_parser(
        "import",
        help=IMPORT_HELP,
        description=IMPORT_DESCRIPTION,
    )
    configure_import_parser(import_parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "compare":
        return run_compare(args)
    if args.command == "fingerprint":
        return run_fingerprint(args)
    if args.command == "run":
        return run_run(args)
    if args.command == "check-github-event":
        return run_check_github_event(args)
    if args.command == "github-exit":
        return run_github_exit(args)
    if args.command == "mcp":
        return run_mcp(args)
    if args.command == "vault":
        return run_vault(args)
    if args.command == "import":
        return run_import(args)
    parser.print_help()
    return 0
