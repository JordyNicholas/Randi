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


def test_alpha_bounds() -> None:
    with pytest.raises(ValidationError):
        Policy(alpha=0.0)
    with pytest.raises(ValidationError):
        Policy(alpha=1.0)
    Policy(alpha=0.05)
