"""Policy loading and path-traversal checks (ADR 0005, ADR 0006)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from randi.domain.errors import ContractError
from randi.domain.models import Policy


def test_load_gate_toml_defaults_and_overrides(tmp_path: Path) -> None:
    path = tmp_path / "gate.toml"
    path.write_text(
        'alpha = 0.01\nmin_cases = 10\nprotected_path_globs = ["evals/**"]\n',
        encoding="utf-8",
    )
    policy = Policy.load(path, root=tmp_path)
    assert policy.alpha == 0.01
    assert policy.min_cases == 10
    assert policy.n_resamples == 9999
    assert policy.seed == 42
    assert policy.protected_path_globs == ("evals/**",)


def test_load_rejects_unknown_toml_keys(tmp_path: Path) -> None:
    path = tmp_path / "gate.toml"
    path.write_text("not_a_field = 1\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        Policy.load(path, root=tmp_path)


def test_load_rejects_absolute_and_traversal_globs(tmp_path: Path) -> None:
    path = tmp_path / "gate.toml"
    path.write_text(
        'protected_path_globs = ["/etc/passwd"]\n',
        encoding="utf-8",
    )
    with pytest.raises((ValidationError, ContractError)):
        Policy.load(path, root=tmp_path)

    path.write_text(
        'protected_path_globs = ["../holdout/**"]\n',
        encoding="utf-8",
    )
    with pytest.raises((ValidationError, ContractError)):
        Policy.load(path, root=tmp_path)


def test_oversized_toml_fails_closed_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.helpers import paired_cases

    from randi.cli import main
    from randi.domain.paths import MAX_INPUT_BYTES

    path = tmp_path / "huge.toml"
    path.write_bytes(b"x" * (MAX_INPUT_BYTES + 1))
    with pytest.raises(ContractError, match="size limit") as exc_info:
        Policy.load(path, root=tmp_path)
    assert "Traceback" not in str(exc_info.value)
    rows = paired_cases(2, baseline_passed=False, candidate_passed=True)
    baseline = tmp_path / "baseline.jsonl"
    candidate = tmp_path / "candidate.jsonl"
    baseline.write_text(
        "\n".join(row.model_dump_json() for row in rows if row.variant == "baseline")
        + "\n",
        encoding="utf-8",
    )
    candidate.write_text(
        "\n".join(row.model_dump_json() for row in rows if row.variant == "candidate")
        + "\n",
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
            str(path),
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.err
    assert "size limit" in captured.err


def test_alpha_bounds() -> None:
    with pytest.raises(ValidationError):
        Policy(alpha=0.0)
    with pytest.raises(ValidationError):
        Policy(alpha=1.0)
    Policy(alpha=0.05)


def test_guardrail_and_slice_alpha_bounds() -> None:
    with pytest.raises(ValidationError):
        Policy(guardrail_alpha=0.0)
    with pytest.raises(ValidationError):
        Policy(slice_alpha=1.0)
    Policy(guardrail_alpha=0.01, slice_alpha=0.01)


def test_load_slice_and_guardrail_fields(tmp_path: Path) -> None:
    path = tmp_path / "gate.toml"
    path.write_text(
        'guardrail_metrics = ["grounding", "toxicity"]\n'
        'slices = ["lang:en", "lang:de"]\n'
        "min_slice_n = 10\n"
        "strict_slices = true\n",
        encoding="utf-8",
    )
    policy = Policy.load(path, root=tmp_path)
    assert policy.guardrail_metrics == ("grounding", "toxicity")
    assert policy.slices == ("lang:en", "lang:de")
    assert policy.min_slice_n == 10
    assert policy.strict_slices is True
