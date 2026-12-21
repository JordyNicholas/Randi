"""Pure-Python statistical core. Runtime: stdlib + Pydantic only (ADR 0004)."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from typing import NamedTuple

from randi.domain.models import CaseResult


class BootstrapResult(NamedTuple):
    delta: float
    ci_low: float
    ci_high: float
    n_resamples: int
    seed: int


class WilsonInterval(NamedTuple):
    """Two-sided Wilson score interval for a binomial proportion."""

    low: float
    high: float
    z: float


# Phi^{-1}(0.975); stdlib-only 95% Wilson interval (ADR 0004, ADR 0011).
WILSON_Z_95 = 1.959963984540054


def percentile(samples: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile (NumPy `method="linear"`). `q` is in [0, 100]."""
    if not samples:
        raise ValueError("percentile of an empty sample")
    if q < 0 or q > 100:
        raise ValueError("q must be in [0, 100]")
    ordered = sorted(samples)
    n = len(ordered)
    if n == 1:
        return ordered[0]
    pos = (n - 1) * (q / 100.0)
    lo_i = math.floor(pos)
    hi_i = math.ceil(pos)
    if lo_i == hi_i:
        return ordered[lo_i]
    weight = pos - lo_i
    return ordered[lo_i] * (1.0 - weight) + ordered[hi_i] * weight


def paired_percentile_bootstrap(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    n_resamples: int = 9999,
    seed: int = 42,
    alpha: float = 0.05,
) -> BootstrapResult:
    """Paired percentile bootstrap of mean(candidate - baseline).

    Resamples case indices once per replicate and applies them to both series.
    Uses `random.Random(seed)` — not the global RNG, and not NumPy.
    """
    if len(baseline) != len(candidate):
        raise ValueError("paired arrays must have equal length")
    n = len(baseline)
    if n == 0:
        raise ValueError("need at least one paired case")
    if n_resamples < 1:
        raise ValueError("n_resamples must be >= 1")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be in (0, 1)")

    base = list(baseline)
    cand = list(candidate)
    deltas = [c - b for b, c in zip(base, cand, strict=True)]
    point = sum(deltas) / n
    rng = random.Random(seed)
    randrange = rng.randrange
    dist: list[float] = []
    append = dist.append
    for _ in range(n_resamples):
        total = 0.0
        for _i in range(n):
            total += deltas[randrange(n)]
        append(total / n)
    lo = percentile(dist, 100.0 * alpha / 2.0)
    hi = percentile(dist, 100.0 * (1.0 - alpha / 2.0))
    return BootstrapResult(
        delta=point, ci_low=lo, ci_high=hi, n_resamples=n_resamples, seed=seed
    )


def wilson_score_interval(
    successes: int,
    n: int,
    *,
    z: float = WILSON_Z_95,
) -> WilsonInterval:
    """Two-sided Wilson score interval for ``successes / n``.

    Uses only ``math``. ``n`` must be >= 1. Bounds are clamped to ``[0, 1]``.
    """
    if isinstance(successes, bool) or isinstance(n, bool):
        raise ValueError("successes and n must be integers")
    if successes < 0 or n < 1:
        raise ValueError("successes must be >= 0 and n must be >= 1")
    if successes > n:
        raise ValueError("successes must be <= n")
    if not math.isfinite(z) or z <= 0:
        raise ValueError("z must be a positive finite number")
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n) / denom
    low = center - margin
    high = center + margin
    if low < 0.0:
        low = 0.0
    if high > 1.0:
        high = 1.0
    return WilsonInterval(low=low, high=high, z=z)


def exact_mcnemar(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value via binomial / `math.comb`.

    `b` = candidate won and baseline lost; `c` = candidate lost and baseline won.
    """
    if b < 0 or c < 0:
        raise ValueError("discordant counts must be >= 0")
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    numer = sum(math.comb(n, i) for i in range(k + 1))
    pvalue = 2.0 * numer / (2**n)
    return 1.0 if pvalue > 1.0 else float(pvalue)


_LOG2 = math.log(2.0)
_EXACT_BINOM_N = 1023


def exact_mcnemar_one_sided(b: int, c: int) -> float:
    """One-sided exact McNemar p-value for candidate regression.

    ``b`` = candidate won and baseline lost; ``c`` = candidate lost and
    baseline won. Returns ``P(X >= c)`` for ``X ~ Binomial(b + c, 0.5)``.
    ``n == 0`` (no discordant pairs) yields ``1.0``.
    """
    if b < 0 or c < 0:
        raise ValueError("discordant counts must be >= 0")
    n = b + c
    if n == 0 or c <= 0:
        return 1.0
    if c > n:
        return 0.0
    if n <= _EXACT_BINOM_N:
        return _binom_sf_half_exact(n, c)
    return _binom_sf_half_log(n, c)


def _binom_sf_half_exact(n: int, k: int) -> float:
    """P(X >= k) for X ~ Binomial(n, 0.5) via integer recurrence."""
    denom = 1 << n
    if k > n - k:
        term = math.comb(n, k)
        total = term
        for i in range(k, n):
            term = term * (n - i) // (i + 1)
            total += term
        return float(total / denom)
    term = 1
    total = term
    for i in range(0, k - 1):
        term = term * (n - i) // (i + 1)
        total += term
    return float((denom - total) / denom)


def _binom_sf_half_log(n: int, k: int) -> float:
    """P(X >= k) for X ~ Binomial(n, 0.5) via log-space summation."""
    upper = n - k + 1
    if upper <= k:
        value = math.exp(_logsumexp(_log_pmf_range(n, k, n)))
    else:
        value = 1.0 - math.exp(_logsumexp(_log_pmf_range(n, 0, k - 1)))
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


def _log_pmf_range(n: int, start: int, end: int) -> list[float]:
    log_term = (
        math.lgamma(n + 1.0)
        - math.lgamma(start + 1.0)
        - math.lgamma(n - start + 1.0)
        - n * _LOG2
    )
    values = [log_term]
    for i in range(start, end):
        log_term += math.log(n - i) - math.log(i + 1)
        values.append(log_term)
    return values


def _logsumexp(values: Sequence[float]) -> float:
    if not values:
        return -math.inf
    peak = max(values)
    if not math.isfinite(peak):
        return peak
    return peak + math.log(math.fsum(math.exp(value - peak) for value in values))


def pass_at_k(
    success_counts: Sequence[int],
    *,
    n_trials: int,
    k: int,
) -> float | None:
    """τ-bench unbiased pass^k: mean over tasks of C(c, k) / C(n, k).

    If `n < k` or `c < k`, that task contributes 0. Empty input returns None.
    """
    if n_trials < 1 or k < 1:
        raise ValueError("n_trials and k must be >= 1")
    if not success_counts:
        return None
    scores: list[float] = []
    for successes in success_counts:
        if n_trials < k or successes < k:
            scores.append(0.0)
        else:
            scores.append(math.comb(successes, k) / math.comb(n_trials, k))
    return sum(scores) / len(scores)


def abstention_and_confident_error_rates(
    rows: Sequence[CaseResult],
) -> tuple[float | None, float | None]:
    """Return `(abstention_rate, confident_error_rate)` or `(None, None)`.

    `n_valid` excludes infrastructure rows (`passed is None`). Rates are None
    when no row produced the honesty signal (`abstained is not None`) — never
    a fake `0.0`. `n_incorrect` counts `abstained is False` and `correct is False`.
    """
    honesty = [
        row for row in rows if row.passed is not None and row.abstained is not None
    ]
    if not honesty:
        return None, None
    n_valid = len(honesty)
    n_abstained = sum(1 for row in honesty if row.abstained is True)
    n_incorrect = sum(
        1 for row in honesty if row.abstained is False and row.correct is False
    )
    return n_abstained / n_valid, n_incorrect / n_valid
