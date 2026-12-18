"""CLI wiring for check-github-event, github-exit, and GitHub reporter flags."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.helpers import paired_cases

from randi.cli import main

IMMUTABLE = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
IMMUTABLE_SHA256 = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"


def _write_event(path: Path, payload: dict[str, object]) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_check_github_event_denies_fork(tmp_path: Path) -> None:
    event = _write_event(
        tmp_path / "event.json",
        {
            "pull_request": {
                "head": {
                    "sha": IMMUTABLE,
                    "repo": {"full_name": "alice/randi", "fork": True},
                },
                "base": {"repo": {"full_name": "JordyNicholas/Randi"}},
            }
        },
    )
    code = main(
        [
            "check-github-event",
            "--event-path",
            str(event),
            "--event-name",
            "pull_request",
        ]
    )
    assert code == 2


def test_check_github_event_allows_dispatch_sha(tmp_path: Path) -> None:
    event = _write_event(
        tmp_path / "event.json",
        {"inputs": {"commit_sha": IMMUTABLE}},
    )
    code = main(
        [
            "check-github-event",
            "--event-path",
            str(event),
            "--event-name",
            "workflow_dispatch",
        ]
    )
    assert code == 0


def test_github_exit_warning_and_codes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["github-exit", "--cli-exit", "0"]) == 0
    assert main(["github-exit", "--cli-exit", "10"]) == 0
    out = capsys.readouterr().out
    assert "::warning::" in out
    assert main(["github-exit", "--cli-exit", "10", "--strict"]) == 1
    assert main(["github-exit", "--cli-exit", "20"]) == 1
    assert main(["github-exit", "--cli-exit", "2"]) == 1


def _write_pair(tmp_path: Path, n: int) -> tuple[Path, Path]:
    rows = paired_cases(n, baseline_passed=False, candidate_passed=True)
    baseline = tmp_path / "baseline.jsonl"
    candidate = tmp_path / "candidate.jsonl"

    def _write(path: Path, variant: str) -> None:
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                if row.variant == variant:
                    handle.write(row.model_dump_json() + "\n")

    _write(baseline, "baseline")
    _write(candidate, "candidate")
    return baseline, candidate


def test_compare_github_format_and_summary(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline, candidate = _write_pair(tmp_path, 5)
    summary = tmp_path / "step.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_SHA", IMMUTABLE_SHA256)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--format",
            "github",
            "--github-summary",
        ]
    )
    assert code == 10
    out = capsys.readouterr().out
    assert "<!-- randi-gate-report -->" in out
    assert summary.read_text(encoding="utf-8").startswith("<!-- randi-gate-report -->")


def test_check_github_event_allows_sha256_dispatch_sha(tmp_path: Path) -> None:
    event = _write_event(
        tmp_path / "event.json",
        {"inputs": {"commit_sha": IMMUTABLE_SHA256}},
    )
    code = main(
        [
            "check-github-event",
            "--event-path",
            str(event),
            "--event-name",
            "workflow_dispatch",
        ]
    )
    assert code == 0


def test_compare_github_summary_contract_error_exits_2_without_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline, candidate = _write_pair(tmp_path, 5)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--github-summary",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "GITHUB_STEP_SUMMARY" in captured.err
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out


def test_compare_pr_comment_on_push_skips_without_token(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline, candidate = _write_pair(tmp_path, 5)
    event = _write_event(
        tmp_path / "push.json",
        {"ref": "refs/heads/main", "after": IMMUTABLE},
    )
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--github-pr-comment",
            "--github-event-path",
            str(event),
            "--github-event-name",
            "push",
        ]
    )
    captured = capsys.readouterr()
    assert code == 10
    assert "Traceback" not in captured.err
    assert "token" not in captured.err.lower()


def test_compare_fork_guard_denies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline, candidate = _write_pair(tmp_path, 2)
    event = _write_event(
        tmp_path / "fork.json",
        {
            "pull_request": {
                "head": {
                    "sha": IMMUTABLE,
                    "repo": {"full_name": "alice/randi", "fork": True},
                },
                "base": {"repo": {"full_name": "JordyNicholas/Randi"}},
            }
        },
    )
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--github-event-path",
            str(event),
            "--github-event-name",
            "pull_request",
        ]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "fork" in err.lower()
