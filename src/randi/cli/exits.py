"""CLI exit codes (ADR 0005)."""

from __future__ import annotations

import sys
from argparse import Namespace

from randi.domain.models import Decision

EXIT_APPROVE = 0
EXIT_USAGE = 2
EXIT_INCONCLUSIVE = 10
EXIT_BLOCK = 20


def reject_inconclusive_flag_conflict(args: Namespace) -> int | None:
    if getattr(args, "strict", False) and getattr(args, "allow_inconclusive", False):
        print(
            "error: --strict and --allow-inconclusive cannot be combined",
            file=sys.stderr,
        )
        return EXIT_USAGE
    return None


def exit_status(decision: Decision, *, strict: bool, allow_inconclusive: bool) -> int:
    if decision == "APPROVE":
        return EXIT_APPROVE
    if decision == "BLOCK":
        return EXIT_BLOCK
    if strict:
        return EXIT_BLOCK
    if allow_inconclusive:
        return EXIT_APPROVE
    return EXIT_INCONCLUSIVE
