"""Shared GitHub reporter flags for `compare` and `run`."""

from __future__ import annotations

import os
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import cast

from randi.adapters.github_reporter import (
    DEFAULT_API_BASE,
    GitHubReporter,
)
from randi.adapters.json_reporter import JsonReporter
from randi.adapters.markdown import MarkdownReporter
from randi.cli.exits import exit_status
from randi.cli.github_event import load_github_event
from randi.domain.errors import ContractError
from randi.domain.models import GateReport


def add_github_report_arguments(parser: ArgumentParser) -> None:
    parser.add_argument(
        "--github-summary",
        action="store_true",
        help="Append the aggregates-only report to GITHUB_STEP_SUMMARY",
    )
    parser.add_argument(
        "--github-pr-comment",
        action="store_true",
        help="Upsert a sticky aggregates-only pull request comment",
    )
    parser.add_argument(
        "--github-check-run",
        action="store_true",
        help="Create a GitHub Check Run (best-effort unless required)",
    )
    parser.add_argument(
        "--github-check-run-required",
        action="store_true",
        help="Fail if Check Run reporting is denied (HTTP 403 / missing permission)",
    )
    parser.add_argument(
        "--github-event-path",
        help="GitHub event JSON path (default: GITHUB_EVENT_PATH)",
    )
    parser.add_argument(
        "--github-event-name",
        help="GitHub event name (default: GITHUB_EVENT_NAME)",
    )
    parser.add_argument(
        "--github-token-env",
        default="GITHUB_TOKEN",
        help=(
            "Environment variable holding the GitHub token "
            "(default: GITHUB_TOKEN). Never pass the token itself."
        ),
    )
    parser.add_argument(
        "--github-api-url",
        help=(f"GitHub API base URL (default: GITHUB_API_URL or {DEFAULT_API_BASE})"),
    )


def emit_report(args: Namespace, report: GateReport) -> int:
    rendered = render_report(args, report)
    sys.stdout.write(rendered)
    if not rendered.endswith("\n"):
        sys.stdout.write("\n")
    publish_github_if_requested(args, report)
    return exit_status(
        report.decision,
        strict=bool(getattr(args, "strict", False)),
        allow_inconclusive=bool(getattr(args, "allow_inconclusive", False)),
    )


def render_report(args: Namespace, report: GateReport) -> str:
    fmt = getattr(args, "format", "markdown")
    if fmt == "json":
        return JsonReporter().render(report)
    if fmt == "github":
        return GitHubReporter().render(report)
    return MarkdownReporter().render(report)


def publish_github_if_requested(args: Namespace, report: GateReport) -> None:
    summary = bool(getattr(args, "github_summary", False))
    comment = bool(getattr(args, "github_pr_comment", False))
    check_run = bool(getattr(args, "github_check_run", False))
    if not (summary or comment or check_run):
        return
    reporter = github_reporter_from_args(
        args,
        summary=summary,
        sticky_comment=comment,
        check_run=check_run,
    )
    reporter.publish(report)


def github_reporter_from_args(
    args: Namespace,
    *,
    summary: bool,
    sticky_comment: bool,
    check_run: bool,
) -> GitHubReporter:
    event = _optional_event(args)
    repository = os.environ.get("GITHUB_REPOSITORY")
    pr_number = _pr_number(event)
    # Push / dispatch have no issue number; skip the sticky comment cleanly.
    if sticky_comment and pr_number is None:
        sticky_comment = False
    token = None
    if sticky_comment or check_run:
        token = _token_from_env(str(args.github_token_env))
    summary_path = None
    if summary:
        raw = os.environ.get("GITHUB_STEP_SUMMARY")
        if raw is None or not raw.strip():
            raise ContractError("GITHUB_STEP_SUMMARY is not configured")
        summary_path = Path(raw)
    # GITHUB_SHA is only needed for Check Runs; do not validate it for summary.
    head_sha = _head_sha(event) if check_run else None
    api_base = (
        getattr(args, "github_api_url", None)
        or os.environ.get("GITHUB_API_URL")
        or DEFAULT_API_BASE
    )
    return GitHubReporter(
        token=token,
        api_base=str(api_base),
        repository=repository,
        pr_number=pr_number,
        head_sha=head_sha,
        summary_path=summary_path,
        sticky_comment=sticky_comment,
        check_run=check_run,
        check_run_required=bool(getattr(args, "github_check_run_required", False)),
        strict=_strict_from_args(args),
    )


def _strict_from_args(args: Namespace) -> bool:
    if bool(getattr(args, "strict", False)):
        return True
    return os.environ.get("RANDI_STRICT", "").strip().lower() == "true"


def _token_from_env(name: str) -> str:
    token = os.environ.get(name)
    if token is None or not token.strip():
        raise ContractError("GitHub token is missing")
    return token


def _optional_event(args: Namespace) -> dict[str, object] | None:
    path_raw = getattr(args, "github_event_path", None) or os.environ.get(
        "GITHUB_EVENT_PATH"
    )
    if path_raw is None or not str(path_raw).strip():
        return None
    return load_github_event(Path(str(path_raw)))


def _pr_number(event: dict[str, object] | None) -> int | None:
    if event is None:
        return None
    pull = event.get("pull_request")
    if not isinstance(pull, dict):
        return None
    number = cast(dict[str, object], pull).get("number")
    return number if isinstance(number, int) else None


def _head_sha(event: dict[str, object] | None) -> str | None:
    if event is not None:
        pull = event.get("pull_request")
        if isinstance(pull, dict):
            head = cast(dict[str, object], pull).get("head")
            if isinstance(head, dict):
                sha = cast(dict[str, object], head).get("sha")
                if isinstance(sha, str) and sha.strip():
                    return sha.strip()
        after = event.get("after")
        if isinstance(after, str) and after.strip():
            return after.strip()
        inputs = event.get("inputs")
        if isinstance(inputs, dict):
            commit_sha = cast(dict[str, object], inputs).get("commit_sha")
            if isinstance(commit_sha, str) and commit_sha.strip():
                return commit_sha.strip()
    env_sha = os.environ.get("GITHUB_SHA")
    if env_sha is not None and env_sha.strip():
        return env_sha.strip()
    return None
