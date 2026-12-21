"""CLI `randi run` exit codes, flags, and zero-leak reports."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.run_support import (
    BASELINE_SCRIPT,
    CANDIDATE_SCRIPT,
    CANDIDATE_STDERR,
    HOLDOUT_PHRASE,
    python_command,
    write_policy,
    write_script,
    write_vault,
)

from randi.cli import main


def _prepare(tmp_path: Path, n: int = 30) -> dict[str, str]:
    vault = write_vault(tmp_path / "vault.jsonl", n)
    baseline = write_script(tmp_path, "baseline.py", BASELINE_SCRIPT)
    candidate = write_script(tmp_path, "candidate.py", CANDIDATE_SCRIPT)
    config = write_policy(tmp_path / "gate.toml", min_cases=n)
    return {
        "vault": str(vault),
        "baseline": python_command(baseline),
        "candidate": python_command(candidate),
        "config": str(config),
        "cache": str(tmp_path / "cache.sqlite"),
        "state": str(tmp_path / "queries.sqlite"),
    }


def test_run_approve_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = _prepare(tmp_path, n=30)
    code = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--query-state",
            paths["state"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--config",
            paths["config"],
            "--cache",
            paths["cache"],
            "--timeout",
            "10",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert "APPROVE" in captured.out
    assert HOLDOUT_PHRASE not in captured.out
    assert HOLDOUT_PHRASE not in captured.err
    assert CANDIDATE_STDERR not in captured.out
    assert CANDIDATE_STDERR not in captured.err
    assert "trusted" in captured.out.lower()


def test_run_json_has_no_holdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = _prepare(tmp_path, n=5)
    write_policy(Path(paths["config"]), min_cases=5)
    code = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--query-state",
            paths["state"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--config",
            paths["config"],
            "--format",
            "json",
            "--timeout",
            "10",
        ]
    )
    captured = capsys.readouterr()
    assert code in {0, 10}
    payload = json.loads(captured.out)
    dumped = json.dumps(payload)
    assert HOLDOUT_PHRASE not in dumped
    assert CANDIDATE_STDERR not in dumped
    assert "output" not in dumped


def test_run_strict_and_allow_inconclusive_conflict(tmp_path: Path) -> None:
    paths = _prepare(tmp_path, n=2)
    code = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--strict",
            "--allow-inconclusive",
        ]
    )
    assert code == 2


def test_run_scorer_deepeval_without_package_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = _prepare(tmp_path, n=2)
    code = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--query-state",
            paths["state"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--scorer",
            "deepeval",
            "--timeout",
            "10",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "deepeval is not installed" in captured.err


def test_run_github_summary_contract_error_exits_2_without_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = _prepare(tmp_path, n=5)
    write_policy(Path(paths["config"]), min_cases=5)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    code = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--query-state",
            paths["state"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--config",
            paths["config"],
            "--timeout",
            "10",
            "--github-summary",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "GITHUB_STEP_SUMMARY" in captured.err
    assert "Traceback" not in captured.err


def test_run_rejects_empty_and_unclosed_commands(tmp_path: Path) -> None:
    paths = _prepare(tmp_path, n=2)
    empty = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--baseline",
            "   ",
            "--candidate",
            paths["candidate"],
        ]
    )
    assert empty == 2
    unclosed = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--baseline",
            "python 'unterminated",
            "--candidate",
            paths["candidate"],
        ]
    )
    assert unclosed == 2


def test_run_rejects_invalid_set_env(tmp_path: Path) -> None:
    paths = _prepare(tmp_path, n=2)
    missing_eq = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--set-env",
            "NOVALUE",
        ]
    )
    assert missing_eq == 2
    empty_name = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--set-env",
            "=value",
        ]
    )
    assert empty_name == 2


def test_run_pass_env_and_set_env_reach_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.run_support import ENV_DUMP_SCRIPT

    monkeypatch.setenv("DEMO_PASS_ME", "visible-value")
    vault = write_vault(tmp_path / "vault.jsonl", 1)
    config = write_policy(tmp_path / "gate.toml", min_cases=1)
    baseline = write_script(tmp_path, "baseline.py", BASELINE_SCRIPT)
    candidate = write_script(tmp_path, "env_dump.py", ENV_DUMP_SCRIPT)
    code = main(
        [
            "run",
            "--vault",
            str(vault),
            "--query-state",
            str(tmp_path / "q.sqlite"),
            "--baseline",
            python_command(baseline),
            "--candidate",
            python_command(candidate),
            "--config",
            str(config),
            "--pass-env",
            "DEMO_PASS_ME, UNUSED_SKIP",
            "--set-env",
            "DEMO_SET_ME=from-flag",
            "--timeout",
            "10",
        ]
    )
    assert code in {0, 10, 20}
    dumped = json.loads((tmp_path / "env.json").read_text(encoding="utf-8"))
    assert dumped["DEMO_PASS_ME"] == "visible-value"
    assert dumped["DEMO_SET_ME"] == "from-flag"


def test_run_defaults_query_state_beside_vault(tmp_path: Path) -> None:
    paths = _prepare(tmp_path, n=2)
    write_policy(Path(paths["config"]), min_cases=2)
    code = main(
        [
            "run",
            "--vault",
            paths["vault"],
            "--baseline",
            paths["baseline"],
            "--candidate",
            paths["candidate"],
            "--config",
            paths["config"],
            "--timeout",
            "10",
        ]
    )
    assert code in {0, 10, 20}
    assert Path(paths["vault"] + ".queries.sqlite").is_file()


def test_run_help_mentions_isolation(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["run", "--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out.lower()
    assert "vault" in out
    assert "shell" in out
    assert "--scorer" in out
    assert "deepeval" in out
    assert "optional" in out
    assert "not a core runtime dependency" in out or "never a core" in out
    assert "--max-workers" in out


def test_run_rejects_invalid_max_workers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = _prepare(tmp_path, n=2)
    for value in ("0", "33"):
        code = main(
            [
                "run",
                "--vault",
                paths["vault"],
                "--baseline",
                paths["baseline"],
                "--candidate",
                paths["candidate"],
                "--max-workers",
                value,
            ]
        )
        captured = capsys.readouterr()
        assert code == 2
        assert "max-workers" in captured.err
        assert "Traceback" not in captured.err
        assert HOLDOUT_PHRASE not in captured.err
