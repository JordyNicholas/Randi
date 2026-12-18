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
from randi.cli.run import (
    RUN_DESCRIPTION,
    RUN_HELP,
    configure_run_parser,
    run_run,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="randi",
        description=(
            "Anti-Goodhart promotion gate for LLM apps. Compares baseline "
            "and candidate evaluations and returns APPROVE, INCONCLUSIVE, "
            "or BLOCK. Use `randi run` for trusted holdout execution; "
            "`randi compare` is for local or visible runs."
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
    parser.print_help()
    return 0
