"""`randi check-github-event` — SEC-01 fail-closed fork policy guard."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import cast

from randi.application.fork_policy import (
    DEFAULT_TRUSTED_BRANCHES,
    ForkPolicyResult,
    evaluate_fork_policy,
)
from randi.cli.exits import EXIT_APPROVE, EXIT_USAGE
from randi.domain.errors import ContractError
from randi.domain.paths import read_text_limited

CHECK_GITHUB_EVENT_HELP = (
    "Refuse untrusted GitHub events before holdout execution (SEC-01)"
)
CHECK_GITHUB_EVENT_DESCRIPTION = (
    "Evaluate a GitHub Actions event JSON file and exit 0 only when holdout "
    "execution is allowed. Fork pull_request, pull_request_target, and "
    "workflow_dispatch without an immutable 40- or 64-character commit SHA fail "
    "closed (exit 2). Never interpolates event fields into a shell."
)


def configure_github_event_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--event-path",
        help="GitHub event JSON path (default: GITHUB_EVENT_PATH)",
    )
    parser.add_argument(
        "--event-name",
        help="GitHub event name (default: GITHUB_EVENT_NAME)",
    )
    parser.add_argument(
        "--trusted-branch",
        action="append",
        dest="trusted_branches",
        default=[],
        help="Trusted branch for push events (repeatable; default: main)",
    )


def run_check_github_event(args: argparse.Namespace) -> int:
    try:
        result = evaluate_event_from_args(args, required=True)
    except (ContractError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if result is None or not result.allowed:
        message = result.message if result is not None else "holdout execution denied"
        print(f"error: {message}", file=sys.stderr)
        return EXIT_USAGE
    return EXIT_APPROVE


def evaluate_event_from_args(
    args: argparse.Namespace, *, required: bool
) -> ForkPolicyResult | None:
    path_raw = getattr(args, "event_path", None) or getattr(
        args, "github_event_path", None
    )
    env_path = os.environ.get("GITHUB_EVENT_PATH")
    event_path = path_raw or env_path
    if event_path is None or not str(event_path).strip():
        if required:
            raise ContractError("GitHub event path is missing")
        return None
    event_name = (
        getattr(args, "event_name", None)
        or getattr(args, "github_event_name", None)
        or os.environ.get("GITHUB_EVENT_NAME")
        or ""
    )
    payload = load_github_event(Path(str(event_path)))
    branches = tuple(getattr(args, "trusted_branches", None) or ())
    if not branches:
        branches = DEFAULT_TRUSTED_BRANCHES
    return evaluate_fork_policy(str(event_name), payload, trusted_branches=branches)


def enforce_fork_policy(args: argparse.Namespace, *, required: bool = False) -> None:
    result = evaluate_event_from_args(args, required=required)
    if result is None:
        return
    if not result.allowed:
        raise ContractError(result.message)


def load_github_event(path: Path) -> dict[str, object]:
    text = read_text_limited(path, what="GitHub event")
    try:
        payload: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ContractError("GitHub event JSON is malformed") from exc
    except RecursionError as exc:
        raise ContractError("GitHub event JSON is malformed") from exc
    if not isinstance(payload, dict):
        raise ContractError("GitHub event JSON must be an object")
    return cast(dict[str, object], payload)
