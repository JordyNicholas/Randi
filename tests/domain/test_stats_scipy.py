"""Dev-only numerical cross-checks against SciPy (ADR 0004)."""

# SciPy ships without complete py.typed stubs; this file is the only SciPy import.
# pyright: reportMissingTypeStubs=false
# pyright: reportUnknownVariableType=false
# pyright: reportUnknownMemberType=false
# pyright: reportUnknownArgumentType=false
# pyright: reportCallIssue=false

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.stats import binomtest, bootstrap

from randi.domain.stats import (
    exact_mcnemar,
    exact_mcnemar_one_sided,
    paired_percentile_bootstrap,
    percentile,
)


def test_percentile_matches_numpy_linear() -> None:
    samples = [0.1, -0.4, 0.0, 0.8, 0.8, -0.2, 0.3]
    qs = [0.0, 2.5, 50.0, 97.5, 100.0]
    ours = [percentile(samples, q) for q in qs]
    theirs = np.percentile(samples, qs, method="linear")
    np.testing.assert_allclose(ours, theirs, rtol=0, atol=1e-12)


def test_mcnemar_matches_scipy_binomtest() -> None:
    pairs = [(0, 0), (1, 0), (5, 1), (12, 7), (30, 30), (40, 2)]
    for b, c in pairs:
        ours = exact_mcnemar(b, c)
        n = b + c
        if n == 0:
            assert ours == 1.0
            continue
        theirs = binomtest(k=min(b, c), n=n, p=0.5, alternative="two-sided").pvalue
        assert ours == pytest.approx(theirs, rel=0, abs=1e-15)


def test_bootstrap_percentile_endpoints_match_scipy_on_shared_distribution() -> None:
    baseline = np.array([0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0])
    candidate = np.array([1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0])

    def mean_delta(x: np.ndarray, y: np.ndarray) -> float:
        return float(np.mean(y - x))

    scipy_result = bootstrap(
        (baseline, candidate),
        statistic=mean_delta,
        paired=True,
        n_resamples=9999,
        method="percentile",
        rng=42,
        vectorized=False,
    )
    dist = np.asarray(scipy_result.bootstrap_distribution, dtype=float).ravel().tolist()
    lo = percentile(dist, 2.5)
    hi = percentile(dist, 97.5)
    assert lo == pytest.approx(float(scipy_result.confidence_interval.low), abs=1e-12)
    assert hi == pytest.approx(float(scipy_result.confidence_interval.high), abs=1e-12)


def test_paired_bootstrap_agrees_with_scipy_on_zero_inclusion() -> None:
    rng = np.random.default_rng(0)
    baseline = rng.integers(0, 2, size=40).astype(float).tolist()
    candidate = [min(1.0, x + 1.0) if i % 3 == 0 else x for i, x in enumerate(baseline)]

    ours = paired_percentile_bootstrap(
        baseline, candidate, n_resamples=9999, seed=42, alpha=0.05
    )

    def mean_delta(x: np.ndarray, y: np.ndarray) -> float:
        return float(np.mean(y - x))

    scipy_result = bootstrap(
        (np.asarray(baseline, dtype=float), np.asarray(candidate, dtype=float)),
        statistic=mean_delta,
        paired=True,
        n_resamples=9999,
        method="percentile",
        rng=42,
        vectorized=False,
    )
    scipy_low = float(scipy_result.confidence_interval.low)
    scipy_high = float(scipy_result.confidence_interval.high)
    assert ours.delta == pytest.approx(
        float(np.mean(np.asarray(candidate) - np.asarray(baseline))), abs=1e-12
    )
    ours_includes_zero = ours.ci_low <= 0.0 <= ours.ci_high
    scipy_includes_zero = scipy_low <= 0.0 <= scipy_high
    assert ours_includes_zero == scipy_includes_zero
    assert ours.ci_low == pytest.approx(scipy_low, abs=0.05)
    assert ours.ci_high == pytest.approx(scipy_high, abs=0.05)


def test_one_sided_mcnemar_matches_scipy_binomtest() -> None:
    pairs = [(0, 0), (10, 0), (0, 20), (5, 5), (80, 20), (200, 15)]
    for b, c in pairs:
        ours = exact_mcnemar_one_sided(b, c)
        n = b + c
        if n == 0:
            assert ours == 1.0
            continue
        theirs = binomtest(k=c, n=n, p=0.5, alternative="greater").pvalue
        assert ours == pytest.approx(theirs, rel=1e-12, abs=1e-15)


def test_one_sided_mcnemar_large_n_matches_scipy() -> None:
    b, c = 9992, 8
    ours = exact_mcnemar_one_sided(b, c)
    theirs = binomtest(k=c, n=b + c, p=0.5, alternative="greater").pvalue
    assert ours == pytest.approx(theirs, rel=1e-9, abs=1e-12)


def test_mcnemar_uses_math_comb_identity() -> None:
    b, c = 8, 3
    n = b + c
    k = min(b, c)
    expected = min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2**n))
    assert exact_mcnemar(b, c) == expected
