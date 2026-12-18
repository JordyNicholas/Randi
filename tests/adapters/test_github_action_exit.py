"""NFR-13: GitHub Action job mapping for Randi CLI exit codes."""

from __future__ import annotations

from randi.adapters.github_action import INCONCLUSIVE_WARNING, map_cli_exit


def test_approve_succeeds() -> None:
    outcome = map_cli_exit(0, strict=False)
    assert outcome.job_exit == 0
    assert outcome.warning is None


def test_inconclusive_is_non_blocking_warning_by_default() -> None:
    outcome = map_cli_exit(10, strict=False)
    assert outcome.job_exit == 0
    assert outcome.warning == INCONCLUSIVE_WARNING
    assert outcome.warning.startswith("::warning::")


def test_inconclusive_fails_when_strict() -> None:
    outcome = map_cli_exit(10, strict=True)
    assert outcome.job_exit == 1
    assert outcome.warning == INCONCLUSIVE_WARNING


def test_block_fails() -> None:
    outcome = map_cli_exit(20, strict=False)
    assert outcome.job_exit == 1
    assert outcome.warning is None


def test_usage_error_fails() -> None:
    outcome = map_cli_exit(2, strict=False)
    assert outcome.job_exit == 1
