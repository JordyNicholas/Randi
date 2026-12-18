"""CLI `randi compare` exit codes and local/visible notice (ADR 0005)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.helpers import paired_cases

from randi.cli import main


def _write_pair(
    tmp_path: Path,
    n: int,
    *,
    candidate_passed: bool,
    baseline_passed: bool = False,
) -> tuple[Path, Path]:
    rows = paired_cases(
        n, baseline_passed=baseline_passed, candidate_passed=candidate_passed
    )
    baseline = tmp_path / "baseline.jsonl"
    candidate = tmp_path / "candidate.jsonl"
    with baseline.open("w", encoding="utf-8") as handle:
        for row in rows:
            if row.variant == "baseline":
                handle.write(row.model_dump_json() + "\n")
    with candidate.open("w", encoding="utf-8") as handle:
        for row in rows:
            if row.variant == "candidate":
                handle.write(row.model_dump_json() + "\n")
    return baseline, candidate


def test_compare_approve_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline, candidate = _write_pair(tmp_path, 30, candidate_passed=True)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--config",
            _write_config(tmp_path, min_cases=30, n_resamples=21),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "APPROVE" in out
    assert "local or visible" in out.lower()


def test_compare_inconclusive_exits_ten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline, candidate = _write_pair(tmp_path, 5, candidate_passed=True)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
        ]
    )
    assert code == 10
    assert "INCONCLUSIVE" in capsys.readouterr().out


def test_strict_maps_inconclusive_to_block_exit(
    tmp_path: Path,
) -> None:
    baseline, candidate = _write_pair(tmp_path, 5, candidate_passed=True)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--strict",
        ]
    )
    assert code == 20


def test_allow_inconclusive_maps_to_zero(tmp_path: Path) -> None:
    baseline, candidate = _write_pair(tmp_path, 5, candidate_passed=True)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--allow-inconclusive",
        ]
    )
    assert code == 0


def test_strict_and_allow_inconclusive_is_usage_error(tmp_path: Path) -> None:
    baseline, candidate = _write_pair(tmp_path, 5, candidate_passed=True)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--strict",
            "--allow-inconclusive",
        ]
    )
    assert code == 2


def test_compare_block_exits_twenty(tmp_path: Path) -> None:
    baseline, candidate = _write_pair(
        tmp_path, 30, baseline_passed=True, candidate_passed=False
    )
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--config",
            _write_config(tmp_path, min_cases=30, n_resamples=21),
        ]
    )
    assert code == 20


def test_compare_json_format(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline, candidate = _write_pair(tmp_path, 5, candidate_passed=True)
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--format",
            "json",
        ]
    )
    assert code == 10
    payload = json.loads(capsys.readouterr().out)
    assert payload["decision"] == "INCONCLUSIVE"


def test_missing_file_exits_two(tmp_path: Path) -> None:
    code = main(
        [
            "compare",
            "--baseline",
            str(tmp_path / "missing.jsonl"),
            "--candidate",
            str(tmp_path / "also-missing.jsonl"),
        ]
    )
    assert code == 2


def test_config_path_traversal_glob_exits_two(tmp_path: Path) -> None:
    baseline, candidate = _write_pair(tmp_path, 5, candidate_passed=True)
    config = tmp_path / "gate.toml"
    config.write_text(
        'protected_path_globs = ["../secret/**"]\n',
        encoding="utf-8",
    )
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--config",
            str(config),
        ]
    )
    assert code == 2


def test_help_mentions_compare_and_local_visible(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["compare", "--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out.lower()
    assert "baseline" in out
    assert "visible" in out or "local" in out


def _write_config(tmp_path: Path, *, min_cases: int, n_resamples: int) -> str:
    path = tmp_path / "gate.toml"
    path.write_text(
        f"min_cases = {min_cases}\nn_resamples = {n_resamples}\n",
        encoding="utf-8",
    )
    return str(path)
