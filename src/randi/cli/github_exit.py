"""`randi github-exit` — map CLI exit codes onto an Actions job (NFR-13)."""

from __future__ import annotations

import argparse
import sys

from randi.adapters.github_action import map_cli_exit
from randi.cli.exits import EXIT_USAGE

GITHUB_EXIT_HELP = "Map a Randi CLI exit code onto a GitHub Actions job exit"
GITHUB_EXIT_DESCRIPTION = (
    "Translate a Randi process exit code for a GitHub Actions composite step. "
    "APPROVE (0) succeeds. INCONCLUSIVE (10) prints ::warning:: and succeeds "
    "unless --strict is set. BLOCK (20) and usage/contract errors (2) fail."
)


def configure_github_exit_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--cli-exit",
        type=int,
        required=True,
        help="Exit code returned by randi compare or randi run",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat INCONCLUSIVE (10) as a job failure",
    )


def run_github_exit(args: argparse.Namespace) -> int:
    code = args.cli_exit
    if code < 0:
        print("error: --cli-exit must be non-negative", file=sys.stderr)
        return EXIT_USAGE
    outcome = map_cli_exit(code, strict=bool(args.strict))
    if outcome.warning is not None:
        # GitHub Actions annotations are read from stdout.
        print(outcome.warning)
    return outcome.job_exit
