"""Pure-Python statistical core (ADR 0004)."""

from __future__ import annotations

import math

import pytest
from tests.helpers import case_result

from randi.domain.stats import (
    abstention_and_confident_error_rates,
    exact_mcnemar,
    paired_percentile_bootstrap,
    pass_at_k,
    percentile,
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
