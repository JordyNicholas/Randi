"""Pure-Python statistical core (ADR 0004)."""

from __future__ import annotations

import math

import pytest
from tests.helpers import case_result

from randi.domain.stats import (
    WILSON_Z_95,
    abstention_and_confident_error_rates,
    exact_mcnemar,
    exact_mcnemar_one_sided,
    paired_percentile_bootstrap,
    pass_at_k,
    percentile,
    wilson_score_interval,
)


def test_percentile_linear_interpolation() -> None:
    samples = [1.0, 2.0, 3.0, 4.0]
    assert percentile(samples, 0) == 1.0
    assert percentile(samples, 100) == 4.0
    assert percentile(samples, 50) == 2.5


def test_bootstrap_zero_variance_is_degenerate_interval() -> None:
    baseline = [1.0] * 8
    candidate = [1.0] * 8
    result = paired_percentile_bootstrap(
        baseline, candidate, n_resamples=99, seed=42, alpha=0.05
    )
    assert result.delta == 0.0
    assert result.ci_low == 0.0
    assert result.ci_high == 0.0


def test_bootstrap_constant_positive_delta() -> None:
    baseline = [0.0] * 10
    candidate = [1.0] * 10
    result = paired_percentile_bootstrap(
        baseline, candidate, n_resamples=99, seed=42, alpha=0.05
    )
    assert result.delta == 1.0
    assert result.ci_low == 1.0
    assert result.ci_high == 1.0


def _pin_pair(n: int) -> tuple[list[float], list[float]]:
    baseline = [0.1 * (index % 7) for index in range(n)]
    candidate = [
        0.1 * (index % 7) + (0.05 if index % 3 == 0 else -0.02) for index in range(n)
    ]
    return baseline, candidate


def test_bootstrap_pinned_reference_values_from_unmodified_main() -> None:
    """Bit-for-bit pins captured on main @ 6a7f407 before inner-loop changes."""
    baseline, candidate = _pin_pair(30)
    result = paired_percentile_bootstrap(baseline, candidate, n_resamples=9999, seed=42)
    assert result.delta == 0.003333333333333332
    assert result.ci_low == -0.008333333333333338
    assert result.ci_high == 0.015000000000000003
    small_base, small_cand = _pin_pair(20)
    small = paired_percentile_bootstrap(
        small_base, small_cand, n_resamples=400, seed=42
    )
    assert small.delta == 0.004499999999999999
    assert small.ci_low == -0.0060000000000000105
    assert small.ci_high == 0.018500000000000003


def test_bootstrap_is_deterministic() -> None:
    baseline = [0.1 * i for i in range(20)]
    candidate = [0.1 * i + (0.4 if i % 3 == 0 else -0.1) for i in range(20)]
    first = paired_percentile_bootstrap(baseline, candidate, n_resamples=400, seed=42)
    second = paired_percentile_bootstrap(baseline, candidate, n_resamples=400, seed=42)
    other_seed = paired_percentile_bootstrap(
        baseline, candidate, n_resamples=400, seed=7
    )
    assert first == second
    assert first.seed == 42
    assert other_seed.seed == 7
    assert (first.ci_low, first.ci_high) != (other_seed.ci_low, other_seed.ci_high)


def test_percentile_and_bootstrap_reject_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="empty"):
        percentile([], 50)
    with pytest.raises(ValueError, match="q must"):
        percentile([1.0], -1)
    with pytest.raises(ValueError, match="equal length"):
        paired_percentile_bootstrap([1.0], [1.0, 2.0], n_resamples=10)
    with pytest.raises(ValueError, match="at least one"):
        paired_percentile_bootstrap([], [], n_resamples=10)
    with pytest.raises(ValueError, match="n_resamples"):
        paired_percentile_bootstrap([1.0], [1.0], n_resamples=0)
    with pytest.raises(ValueError, match="alpha"):
        paired_percentile_bootstrap([1.0], [1.0], n_resamples=10, alpha=0.0)


def test_bootstrap_ties_include_zero() -> None:
    baseline = [1.0, 0.0, 1.0, 0.0, 1.0, 0.0]
    candidate = [1.0, 0.0, 1.0, 0.0, 1.0, 0.0]
    result = paired_percentile_bootstrap(
        baseline, candidate, n_resamples=999, seed=42, alpha=0.05
    )
    assert result.delta == 0.0
    assert result.ci_low <= 0.0 <= result.ci_high


def test_exact_mcnemar_hand_calculation() -> None:
    # b=5, c=1, n=6, k=1; P(X<=1)=7/64; two-sided = 14/64
    assert exact_mcnemar(5, 1) == pytest.approx(14 / 64)
    assert exact_mcnemar(0, 0) == 1.0
    assert exact_mcnemar(3, 3) == 1.0


def test_exact_mcnemar_symmetric() -> None:
    assert exact_mcnemar(4, 1) == exact_mcnemar(1, 4)


def _exact_one_sided_comb(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    numer = sum(math.comb(n, i) for i in range(c, n + 1))
    return float(numer / (2**n))


def test_exact_mcnemar_one_sided_matches_binomial_tail() -> None:
    pairs = (
        (0, 0),
        (10, 0),
        (0, 20),
        (5, 5),
        (1, 4),
        (40, 2),
        (80, 20),
        (100, 100),
        (200, 15),
        (0, 200),
    )
    for b, c in pairs:
        ours = exact_mcnemar_one_sided(b, c)
        expected = _exact_one_sided_comb(b, c)
        assert ours == pytest.approx(expected, rel=1e-12, abs=1e-15)


def test_exact_mcnemar_one_sided_large_n_is_fast_and_accurate() -> None:
    import time

    n = 10_000
    start = time.perf_counter()
    mixed = exact_mcnemar_one_sided(n // 2, n // 2)
    tail = exact_mcnemar_one_sided(n - 8, 8)
    extreme = exact_mcnemar_one_sided(0, n)
    elapsed = time.perf_counter() - start
    assert elapsed < 1.0
    log_mid = math.lgamma(n + 1) - 2.0 * math.lgamma(n // 2 + 1) - n * math.log(2)
    expected_mixed = 0.5 + 0.5 * math.exp(log_mid)
    assert mixed == pytest.approx(expected_mixed, rel=1e-10, abs=1e-12)
    assert mixed > 0.5
    lower_logs = [
        math.lgamma(n + 1)
        - math.lgamma(i + 1)
        - math.lgamma(n - i + 1)
        - n * math.log(2)
        for i in range(8)
    ]
    peak = max(lower_logs)
    lower = math.exp(
        peak + math.log(math.fsum(math.exp(value - peak) for value in lower_logs))
    )
    assert tail == pytest.approx(1.0 - lower, rel=1e-9, abs=1e-12)
    assert extreme == pytest.approx(0.0, abs=1e-300)


def test_pass_at_k_tau_bench_estimator() -> None:
    assert pass_at_k([1, 0, 1], n_trials=1, k=1) == pytest.approx(2 / 3)
    assert pass_at_k([2, 1, 0], n_trials=2, k=2) == pytest.approx(1 / 3)
    assert pass_at_k([3], n_trials=2, k=3) == 0.0
    assert pass_at_k([], n_trials=2, k=1) is None


def test_pass_at_k_unbiased_formula() -> None:
    n_trials, k, successes = 5, 2, 3
    expected = math.comb(successes, k) / math.comb(n_trials, k)
    assert pass_at_k([successes], n_trials=n_trials, k=k) == expected


def test_honesty_rates_none_when_signal_absent() -> None:
    rows = [
        case_result(case_id="a", passed=True, abstained=None, correct=None),
        case_result(case_id="b", passed=False, abstained=None, correct=None),
    ]
    abstention, confident_error = abstention_and_confident_error_rates(rows)
    assert abstention is None
    assert confident_error is None


def test_honesty_rates_exclude_infra_and_count_confident_errors() -> None:
    rows = [
        case_result(case_id="a", passed=True, abstained=False, correct=True),
        case_result(case_id="b", passed=False, abstained=True, correct=None),
        case_result(case_id="c", passed=False, abstained=False, correct=False),
        case_result(
            case_id="d",
            passed=None,
            error="timeout",
            abstained=None,
            correct=None,
        ),
    ]
    abstention, confident_error = abstention_and_confident_error_rates(rows)
    assert abstention == pytest.approx(1 / 3)
    assert confident_error == pytest.approx(1 / 3)


def test_wilson_score_interval_bounds_and_known_values() -> None:
    zero = wilson_score_interval(0, 64)
    assert zero.low == 0.0
    expected_high = (WILSON_Z_95**2) / (64 + WILSON_Z_95**2)
    assert zero.high == pytest.approx(expected_high)
    assert zero.z == WILSON_Z_95
    sure = wilson_score_interval(64, 64)
    assert sure.high == 1.0
    assert sure.low == pytest.approx(1.0 - expected_high)
    mid = wilson_score_interval(50, 100)
    assert mid.low < 0.5 < mid.high
    wider = wilson_score_interval(5, 10)
    assert wider.high - wider.low > mid.high - mid.low


def test_wilson_score_interval_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError):
        wilson_score_interval(0, 0)
    with pytest.raises(ValueError):
        wilson_score_interval(2, 1)
    with pytest.raises(ValueError):
        wilson_score_interval(True, 10)  # type: ignore[arg-type]


def test_honesty_rates_none_when_only_infra() -> None:
    rows = [
        case_result(
            case_id="a",
            passed=None,
            error="boom",
            abstained=None,
            correct=None,
        )
    ]
    assert abstention_and_confident_error_rates(rows) == (None, None)
