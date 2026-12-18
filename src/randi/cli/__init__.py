"""Command-line interface for Randi."""

from __future__ import annotations

import argparse
import sys

from randi import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="randi",
        description=(
            "Anti-Goodhart promotion gate for LLM apps. Compares baseline "
            "and candidate evaluations and returns APPROVE, INCONCLUSIVE, "
            "or BLOCK."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = sys.argv[1:] if argv is None else argv
    parser.parse_args(args)
    parser.print_help()
    return 0
