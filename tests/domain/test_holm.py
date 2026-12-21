"""Holm-Bonferroni step-down (ADR 0012). Independent of SciPy."""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from randi.domain.holm import holm_bonferroni
from randi.domain.stats import exact_mcnemar_one_sided


def test_empty_family_returns_empty() -> None:
    assert holm_bonferroni((), alpha=0.05) == ()


def test_single_test_adjusted_equals_raw() -> None:
    items = holm_bonferroni((("a", 0.03),), alpha=0.05)
    assert len(items) == 1
    assert items[0].id == "a"
    assert items[0].raw_p == 0.03
    assert items[0].adjusted_p == pytest.approx(0.03)
    assert items[0].rejected is True
    items_fail = holm_bonferroni((("a", 0.06),), alpha=0.05)
    assert items_fail[0].rejected is False


def test_holm_1979_style_four_tests() -> None:
    """Hand calculation: p = 0.01, 0.04, 0.03, 0.005; m=4; alpha=0.05.

    Sorted: 0.005, 0.01, 0.03, 0.04
    adj: min(1, 4*0.005)=0.02
         min(1, max(0.02, 3*0.01))=0.03
         min(1, max(0.03, 2*0.03))=0.06
         min(1, max(0.06, 1*0.04))=0.06
    Step-down: 0.005 <= 0.0125 yes; 0.01 <= 0.0167 yes; 0.03 <= 0.025 no.
    """
    items = holm_bonferroni(
        (("w", 0.01), ("x", 0.04), ("y", 0.03), ("z", 0.005)),
        alpha=0.05,
    )
    by_id = {item.id: item for item in items}
    assert by_id["z"].adjusted_p == pytest.approx(0.02)
    assert by_id["w"].adjusted_p == pytest.approx(0.03)
    assert by_id["y"].adjusted_p == pytest.approx(0.06)
    assert by_id["x"].adjusted_p == pytest.approx(0.06)
    assert by_id["z"].rejected is True
    assert by_id["w"].rejected is True
    assert by_id["y"].rejected is False
    assert by_id["x"].rejected is False


def test_raw_p_zero_and_one() -> None:
    items = holm_bonferroni((("zero", 0.0), ("one", 1.0)), alpha=0.05)
    by_id = {item.id: item for item in items}
    assert by_id["zero"].adjusted_p == 0.0
    assert by_id["zero"].rejected is True
    assert by_id["one"].adjusted_p == 1.0
    assert by_id["one"].rejected is False


def test_ties_are_deterministic_and_monotone() -> None:
    items = holm_bonferroni((("a", 0.02), ("b", 0.02), ("c", 0.02)), alpha=0.05)
    adjusted = [item.adjusted_p for item in items]
    assert adjusted == sorted(adjusted) or all(
        items[i].adjusted_p <= items[j].adjusted_p
        for i in range(3)
        for j in range(i, 3)
        if items[i].raw_p <= items[j].raw_p
    )
    assert all(item.adjusted_p == pytest.approx(0.06) for item in items)


def test_rejects_nan_inf_and_out_of_range() -> None:
    with pytest.raises(ValueError, match="raw_p"):
        holm_bonferroni((("a", math.nan),))
    with pytest.raises(ValueError, match="raw_p"):
        holm_bonferroni((("a", math.inf),))
    with pytest.raises(ValueError, match="raw_p"):
        holm_bonferroni((("a", -math.inf),))
    with pytest.raises(ValueError, match="raw_p"):
        holm_bonferroni((("a", -0.01),))
    with pytest.raises(ValueError, match="raw_p"):
        holm_bonferroni((("a", 1.01),))
    with pytest.raises(ValueError, match="alpha"):
        holm_bonferroni((("a", 0.1),), alpha=0.0)
    with pytest.raises(ValueError, match="alpha"):
        holm_bonferroni((("a", 0.1),), alpha=1.0)
    with pytest.raises(ValueError, match="alpha"):
        holm_bonferroni((("a", 0.1),), alpha=math.nan)


def _step_down_reject(raw: list[float], alpha: float) -> list[bool]:
    m = len(raw)
    order = sorted(range(m), key=lambda index: (raw[index], index))
    rejected = [False] * m
    for rank, index in enumerate(order, start=1):
        if raw[index] <= alpha / (m - rank + 1):
            rejected[index] = True
            continue
        break
    return rejected


def test_adjusted_p_rejection_matches_step_down() -> None:
    raw = [0.01, 0.04, 0.03, 0.005]
    items = holm_bonferroni(
        tuple((str(index), value) for index, value in enumerate(raw)),
        alpha=0.05,
    )
    expected = _step_down_reject(raw, 0.05)
    assert [item.rejected for item in items] == expected


@given(
    values=st.lists(
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
        min_size=0,
        max_size=12,
    )
)
@settings(max_examples=80)
def test_adjusted_p_monotone_in_sorted_raw_order(values: list[float]) -> None:
    tests = tuple((f"t{index}", value) for index, value in enumerate(values))
    items = holm_bonferroni(tests, alpha=0.05)
    ordered = sorted(items, key=lambda item: (item.raw_p, item.id))
    running = 0.0
    for item in ordered:
        assert 0.0 <= item.adjusted_p <= 1.0
        assert item.adjusted_p + 1e-12 >= running
        running = item.adjusted_p
        assert item.rejected is (item.adjusted_p <= 0.05)
    expected = _step_down_reject(values, 0.05)
    assert [item.rejected for item in items] == expected


def test_one_sided_mcnemar_regression_direction() -> None:
    assert exact_mcnemar_one_sided(0, 0) == 1.0
    assert exact_mcnemar_one_sided(10, 0) == 1.0
    worse = exact_mcnemar_one_sided(0, 20)
    assert worse == pytest.approx(2**-20)
    assert worse < 1e-5
    mixed = exact_mcnemar_one_sided(5, 5)
    assert mixed == pytest.approx(0.5, abs=0.2)
