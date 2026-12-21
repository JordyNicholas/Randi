"""Dev-only Holm reference against SciPy when the method exists (ADR 0012)."""

# pyright: reportMissingTypeStubs=false
# pyright: reportUnknownVariableType=false
# pyright: reportUnknownMemberType=false
# pyright: reportUnknownArgumentType=false
# pyright: reportCallIssue=false

from __future__ import annotations

import numpy as np
import pytest

from randi.domain.holm import holm_bonferroni


def _holm_numpy(raw: list[float], alpha: float) -> tuple[list[float], list[bool]]:
    """Independent numpy implementation of the same monotone formula."""
    m = len(raw)
    order = sorted(range(m), key=lambda index: (raw[index], index))
    adjusted = [0.0] * m
    running = 0.0
    for rank, index in enumerate(order, start=1):
        running = min(1.0, max(running, (m - rank + 1) * raw[index]))
        adjusted[index] = running
    rejected = [value <= alpha for value in adjusted]
    return adjusted, rejected


def test_holm_matches_independent_numpy_reference() -> None:
    raw = [0.0, 0.001, 0.02, 0.049, 0.05, 0.2, 1.0]
    items = holm_bonferroni(
        tuple((f"t{index}", value) for index, value in enumerate(raw)),
        alpha=0.05,
    )
    adj, rejected = _holm_numpy(raw, 0.05)
    np.testing.assert_allclose([item.adjusted_p for item in items], adj, atol=1e-15)
    assert [item.rejected for item in items] == rejected


def test_holm_matches_scipy_false_discovery_control_if_holm_exists() -> None:
    scipy_stats = pytest.importorskip("scipy.stats")
    control = getattr(scipy_stats, "false_discovery_control", None)
    if control is None:
        pytest.skip("scipy.stats.false_discovery_control is unavailable")
    raw = np.array([0.01, 0.04, 0.03, 0.005], dtype=float)
    try:
        scipy_adj = np.asarray(control(raw, method="holm"), dtype=float)
    except (TypeError, ValueError):
        pytest.skip("scipy.stats.false_discovery_control has no Holm method")
    items = holm_bonferroni(
        tuple((f"t{index}", float(value)) for index, value in enumerate(raw)),
        alpha=0.05,
    )
    np.testing.assert_allclose(
        [item.adjusted_p for item in items],
        scipy_adj,
        atol=1e-12,
        rtol=0,
    )
