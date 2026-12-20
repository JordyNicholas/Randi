"""Coverage for GitHub reporter CLI wiring. Aggregates only; no holdout text."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest
from tests.helpers import paired_cases

from randi.cli.github_report import (
    emit_report,
    github_reporter_from_args,
    publish_github_if_requested,
    render_report,
)
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.models import GateReport, PairedDataset, Policy

# GitHub Actions injects these; tests that assert absence must isolate them.
_GITHUB_ENV_KEYS = (
    "GITHUB_SHA",
    "GITHUB_REPOSITORY",
    "GITHUB_STEP_SUMMARY",
    "GITHUB_EVENT_NAME",
    "GITHUB_EVENT_PATH",
    "GITHUB_API_URL",
    "GITHUB_TOKEN",
)


def _isolate_github_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _GITHUB_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _args(**overrides: object) -> Namespace:
    payload: dict[str, object] = {
        "format": "markdown",
        "strict": False,
        "allow_inconclusive": False,
        "github_summary": False,
        "github_pr_comment": False,
        "github_check_run": False,
        "github_check_run_required": False,
        "github_event_path": None,
        "github_event_name": None,
        "github_token_env": "GITHUB_TOKEN",
        "github_api_url": None,
    }
    payload.update(overrides)
    return Namespace(**payload)


def _report() -> GateReport:
    rows = paired_cases(2, baseline_passed=False, candidate_passed=True)
    return evaluate(
        PairedDataset(results=tuple(rows)), policy=Policy(n_resamples=21, min_cases=1)
    )


def test_render_report_json_and_github_and_markdown() -> None:
    report = _report()
    md = render_report(_args(format="markdown"), report)
    js = render_report(_args(format="json"), report)
    gh = render_report(_args(format="github"), report)
    assert "APPROVE" in md or "INCONCLUSIVE" in md or "BLOCK" in md
    parsed = json.loads(js)
    assert "decision" in parsed
    assert "<!-- randi-gate-report -->" in gh


def test_publish_is_noop_without_flags() -> None:
    publish_github_if_requested(_args(), _report())


def test_github_summary_requires_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    with pytest.raises(ContractError, match="GITHUB_STEP_SUMMARY"):
        github_reporter_from_args(
            _args(github_summary=True),
            summary=True,
            sticky_comment=False,
            check_run=False,
        )


def test_missing_token_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    event = tmp_path / "pr.json"
    event.write_text(
        json.dumps({"pull_request": {"number": 7, "head": {"sha": "a" * 40}}}),
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="token"):
        github_reporter_from_args(
            _args(github_pr_comment=True, github_event_path=str(event)),
            summary=False,
            sticky_comment=True,
            check_run=False,
        )


def test_head_sha_from_event_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    monkeypatch.setenv("GITHUB_REPOSITORY", "org/randi")
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps(
            {
                "pull_request": {
                    "number": 3,
                    "head": {"sha": "a" * 40},
                }
            }
        ),
        encoding="utf-8",
    )
    reporter = github_reporter_from_args(
        _args(github_event_path=str(event), github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._head_sha == "a" * 40  # type: ignore[reportPrivateUsage]


def test_head_sha_from_after_and_dispatch_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    monkeypatch.setenv("GITHUB_SHA", "b" * 40)
    after = tmp_path / "push.json"
    after.write_text(json.dumps({"after": "c" * 40}), encoding="utf-8")
    reporter = github_reporter_from_args(
        _args(github_event_path=str(after), github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._head_sha == "c" * 40  # type: ignore[reportPrivateUsage]
    dispatch = tmp_path / "dispatch.json"
    dispatch.write_text(
        json.dumps({"inputs": {"commit_sha": "d" * 40}}), encoding="utf-8"
    )
    reporter2 = github_reporter_from_args(
        _args(github_event_path=str(dispatch), github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter2._head_sha == "d" * 40  # type: ignore[reportPrivateUsage]
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    reporter3 = github_reporter_from_args(
        _args(github_event_path=str(empty), github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter3._head_sha is None  # type: ignore[reportPrivateUsage]


def test_sticky_comment_skipped_without_pr_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    event = tmp_path / "push.json"
    event.write_text(json.dumps({"after": "e" * 40}), encoding="utf-8")
    reporter = github_reporter_from_args(
        _args(github_event_path=str(event), github_pr_comment=True),
        summary=False,
        sticky_comment=True,
        check_run=False,
    )
    assert reporter._sticky_comment is False  # type: ignore[reportPrivateUsage]


def test_strict_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("RANDI_STRICT", "true")
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    reporter = github_reporter_from_args(
        _args(github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._strict is True  # type: ignore[reportPrivateUsage]


def test_pr_number_ignores_non_int(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps({"pull_request": {"number": "3", "head": {"sha": "a" * 40}}}),
        encoding="utf-8",
    )
    reporter = github_reporter_from_args(
        _args(github_event_path=str(event), github_pr_comment=True),
        summary=False,
        sticky_comment=True,
        check_run=False,
    )
    assert reporter._pr_number is None  # type: ignore[reportPrivateUsage]


def test_emit_report_writes_trailing_newline(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = emit_report(_args(), _report())
    captured = capsys.readouterr()
    assert code in (0, 1, 2)
    assert captured.out.endswith("\n")
    assert "UNIQUE_HOLDOUT" not in captured.out


def test_event_path_and_api_url_from_env_and_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"after": "c" * 40}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    reporter = github_reporter_from_args(
        _args(
            github_event_path=None,
            github_check_run=True,
            github_api_url="https://ghe.example/api/v3",
            github_check_run_required=True,
        ),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._head_sha == "c" * 40  # type: ignore[reportPrivateUsage]
    assert reporter._api_base == "https://ghe.example/api/v3"  # type: ignore[reportPrivateUsage]
    assert reporter._check_run_required is True  # type: ignore[reportPrivateUsage]


def test_empty_event_path_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_SHA", "a" * 64)
    monkeypatch.setenv("GITHUB_REPOSITORY", "org/randi")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    monkeypatch.setenv("GITHUB_EVENT_PATH", "   ")
    reporter = github_reporter_from_args(
        _args(github_event_path="  ", github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._head_sha is None  # type: ignore[reportPrivateUsage]


def test_strict_from_args_not_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.delenv("RANDI_STRICT", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    reporter = github_reporter_from_args(
        _args(strict=True, github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._strict is True  # type: ignore[reportPrivateUsage]


def test_head_sha_skips_blank_pull_then_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps({"pull_request": {"head": {"sha": "  "}}, "after": "c" * 40}),
        encoding="utf-8",
    )
    reporter = github_reporter_from_args(
        _args(github_event_path=str(event), github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._head_sha == "c" * 40  # type: ignore[reportPrivateUsage]


def test_head_sha_from_github_sha_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_github_env(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "t" * 8)
    monkeypatch.setenv("GITHUB_SHA", "e" * 40)
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    reporter = github_reporter_from_args(
        _args(github_event_path=str(empty), github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter._head_sha == "e" * 40  # type: ignore[reportPrivateUsage]
    monkeypatch.setenv("GITHUB_SHA", "   ")
    reporter2 = github_reporter_from_args(
        _args(github_event_path=str(empty), github_check_run=True),
        summary=False,
        sticky_comment=False,
        check_run=True,
    )
    assert reporter2._head_sha is None  # type: ignore[reportPrivateUsage]


def test_emit_report_adds_newline_when_render_omits_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def render_without_newline(_self: object, _report: GateReport) -> str:
        return "no-newline"

    monkeypatch.setattr(
        "randi.cli.github_report.JsonReporter.render",
        render_without_newline,
    )
    code = emit_report(_args(format="json"), _report())
    captured = capsys.readouterr()
    assert code in (0, 1, 2)
    assert captured.out.endswith("\n")
    assert captured.out.startswith("no-newline")


def test_github_event_malformed_and_non_object(
    tmp_path: Path,
) -> None:
    from randi.cli.github_event import load_github_event

    bad = tmp_path / "bad.json"
    bad.write_text("not-json", encoding="utf-8")
    with pytest.raises(ContractError, match="malformed"):
        load_github_event(bad)
    arr = tmp_path / "arr.json"
    arr.write_text("[1]", encoding="utf-8")
    with pytest.raises(ContractError, match="object"):
        load_github_event(arr)


def test_github_event_recursion_error_is_content_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from randi.cli.github_event import load_github_event

    event = tmp_path / "event.json"
    event.write_text("{}", encoding="utf-8")

    def boom(_text: object) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("randi.cli.github_event.json.loads", boom)
    with pytest.raises(ContractError, match="malformed") as exc_info:
        load_github_event(event)
    assert "RecursionError" not in str(exc_info.value)
    assert "too deep" not in str(exc_info.value)
