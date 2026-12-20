"""Thresholdout and Ladder release mechanisms (FR-21, ADR 0009)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError
from tests.helpers import case_result

from randi.domain.adaptive import (
    BudgetSnapshot,
    LadderParams,
    MechanismKind,
    ReleaseKind,
    ThresholdoutParams,
    apply_ladder,
    apply_thresholdout,
    candidate_holdout_pass_rate,
    require_finite,
)
from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.noise import NoiseFamily, SeededNoise


class _ScriptedNoise:
    def __init__(self, draws: list[float]) -> None:
        self._draws = list(draws)
        self.scales: list[float] = []

    def sample(self, *, family: NoiseFamily, scale: float) -> float:
        self.scales.append(scale)
        if not self._draws:
            raise AssertionError("unexpected noise sample")
        return self._draws.pop(0)


class _BoomNoise:
    def sample(self, *, family: NoiseFamily, scale: float) -> float:
        raise AssertionError("must not sample noise at budget 0")


def _snapshot(
    *,
    remaining: int = 3,
    consumed: int = 0,
    max_budget: int = 3,
    r_best: float | None = None,
    mechanism: MechanismKind = MechanismKind.THRESHOLDOUT,
    threshold_gamma: float | None = None,
) -> BudgetSnapshot:
    return BudgetSnapshot(
        remaining=remaining,
        consumed=consumed,
        max_budget=max_budget,
        r_best=r_best,
        mechanism=mechanism,
        threshold_gamma=threshold_gamma,
    )


def test_thresholdout_releases_visible_when_within_threshold() -> None:
    params = ThresholdoutParams(threshold=0.05, sigma=0.0)
    noise = SeededNoise(seed=42)
    state = _snapshot()
    decision = apply_thresholdout(
        visible_score=0.80,
        holdout_score=0.81,
        state=state,
        params=params,
        noise=noise,
    )
    assert decision.kind is ReleaseKind.VISIBLE
    assert decision.released_score == 0.80
    assert decision.budget_consumed_this_query == 0
    assert decision.budget_remaining == 3
    assert decision.mechanism is MechanismKind.THRESHOLDOUT


def test_thresholdout_releases_noised_holdout_and_consumes_budget() -> None:
    params = ThresholdoutParams(threshold=0.01, sigma=0.0)
    noise = SeededNoise(seed=42)
    state = _snapshot(remaining=2, consumed=1, max_budget=3)
    decision = apply_thresholdout(
        visible_score=0.90,
        holdout_score=0.50,
        state=state,
        params=params,
        noise=noise,
    )
    assert decision.kind is ReleaseKind.NOISED_HOLDOUT
    assert decision.released_score == 0.50
    assert decision.budget_consumed_this_query == 1
    assert decision.budget_remaining == 1
    assert decision.next_consumed == 2


def test_thresholdout_fail_closed_when_over_threshold_and_budget_zero() -> None:
    params = ThresholdoutParams(threshold=0.01, sigma=0.0)
    state = _snapshot(remaining=0, consumed=3, max_budget=3)
    with pytest.raises(QueryBudgetExceeded, match="budget exhausted"):
        apply_thresholdout(
            visible_score=0.90,
            holdout_score=0.10,
            state=state,
            params=params,
            noise=_BoomNoise(),
        )


def test_thresholdout_exact_match_at_budget_zero_is_exhausted() -> None:
    params = ThresholdoutParams(threshold=0.2, sigma=0.0)
    state = _snapshot(remaining=0, consumed=2, max_budget=2)
    with pytest.raises(QueryBudgetExceeded, match="budget exhausted"):
        apply_thresholdout(
            visible_score=0.55,
            holdout_score=0.55,
            state=state,
            params=params,
            noise=_BoomNoise(),
        )


def test_thresholdout_sigma_zero_is_deterministic() -> None:
    params = ThresholdoutParams(threshold=0.0, sigma=0.0)
    first = apply_thresholdout(
        visible_score=0.4,
        holdout_score=0.7,
        state=_snapshot(),
        params=params,
        noise=SeededNoise(seed=1),
    )
    second = apply_thresholdout(
        visible_score=0.4,
        holdout_score=0.7,
        state=_snapshot(),
        params=params,
        noise=SeededNoise(seed=99),
    )
    assert first.released_score == second.released_score == 0.7


def test_thresholdout_seeded_noise_is_reproducible() -> None:
    params = ThresholdoutParams(threshold=0.0, sigma=0.05)
    a = apply_thresholdout(
        visible_score=0.1,
        holdout_score=0.9,
        state=_snapshot(),
        params=params,
        noise=SeededNoise(seed=42),
    )
    b = apply_thresholdout(
        visible_score=0.1,
        holdout_score=0.9,
        state=_snapshot(),
        params=params,
        noise=SeededNoise(seed=42),
    )
    assert a.released_score == b.released_score
    assert a.kind is ReleaseKind.NOISED_HOLDOUT
    assert a.released_score is not None
    assert a.released_score != 0.9


def test_thresholdout_rejects_non_finite_scores() -> None:
    params = ThresholdoutParams(threshold=0.05, sigma=0.0)
    noise = SeededNoise(seed=42)
    state = _snapshot()
    with pytest.raises(ContractError):
        apply_thresholdout(
            visible_score=math.nan,
            holdout_score=0.5,
            state=state,
            params=params,
            noise=noise,
        )
    with pytest.raises(ContractError):
        apply_thresholdout(
            visible_score=0.5,
            holdout_score=math.inf,
            state=state,
            params=params,
            noise=noise,
        )


def test_thresholdout_params_forbid_extra_and_non_finite() -> None:
    with pytest.raises(ValidationError):
        ThresholdoutParams(threshold=0.1, sigma=0.1, extra=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ThresholdoutParams(threshold=math.nan, sigma=0.1)
    with pytest.raises(ValidationError):
        ThresholdoutParams(threshold=0.1, sigma=-0.01)


def test_ladder_first_improvement_consumes_and_rounds_down() -> None:
    params = LadderParams(eta=0.05)
    state = _snapshot(mechanism=MechanismKind.LADDER)
    decision = apply_ladder(holdout_score=0.73, state=state, params=params)
    assert decision.kind is ReleaseKind.LADDER_IMPROVED
    assert decision.released_score == pytest.approx(0.70)
    assert decision.improved is True
    assert decision.budget_consumed_this_query == 1
    assert decision.budget_remaining == 2
    assert decision.next_r_best == pytest.approx(0.70)


def test_ladder_non_improvement_returns_r_best_without_consuming() -> None:
    params = LadderParams(eta=0.05)
    state = _snapshot(
        remaining=2,
        consumed=1,
        max_budget=3,
        r_best=0.70,
        mechanism=MechanismKind.LADDER,
    )
    decision = apply_ladder(holdout_score=0.72, state=state, params=params)
    assert decision.kind is ReleaseKind.LADDER_BEST
    assert decision.released_score == pytest.approx(0.70)
    assert decision.improved is False
    assert decision.budget_consumed_this_query == 0
    assert decision.budget_remaining == 2
    assert decision.next_r_best == pytest.approx(0.70)


def test_ladder_improvement_requires_more_than_eta() -> None:
    params = LadderParams(eta=0.05)
    state = _snapshot(
        remaining=2,
        consumed=1,
        max_budget=3,
        r_best=0.70,
        mechanism=MechanismKind.LADDER,
    )
    decision = apply_ladder(holdout_score=0.76, state=state, params=params)
    assert decision.kind is ReleaseKind.LADDER_IMPROVED
    assert decision.released_score == pytest.approx(0.75)
    assert decision.improved is True
    assert decision.budget_consumed_this_query == 1
    assert decision.next_r_best == pytest.approx(0.75)


def test_ladder_fail_closed_when_improvement_and_budget_zero() -> None:
    params = LadderParams(eta=0.05)
    state = _snapshot(
        remaining=0,
        consumed=1,
        max_budget=1,
        r_best=0.50,
        mechanism=MechanismKind.LADDER,
    )
    with pytest.raises(QueryBudgetExceeded, match="budget exhausted"):
        apply_ladder(holdout_score=0.90, state=state, params=params)


def test_ladder_non_improving_query_at_budget_zero_is_exhausted() -> None:
    params = LadderParams(eta=0.05)
    state = _snapshot(
        remaining=0,
        consumed=1,
        max_budget=1,
        r_best=0.80,
        mechanism=MechanismKind.LADDER,
    )
    with pytest.raises(QueryBudgetExceeded, match="budget exhausted"):
        apply_ladder(holdout_score=0.81, state=state, params=params)


def test_ladder_fail_closed_on_first_query_when_budget_zero() -> None:
    params = LadderParams(eta=0.05)
    state = _snapshot(
        remaining=0,
        consumed=2,
        max_budget=2,
        r_best=None,
        mechanism=MechanismKind.LADDER,
    )
    with pytest.raises(QueryBudgetExceeded, match="budget exhausted"):
        apply_ladder(holdout_score=0.40, state=state, params=params)


def test_ladder_does_not_leak_exact_candidate_holdout() -> None:
    params = LadderParams(eta=0.1)
    state = _snapshot(
        remaining=2,
        consumed=0,
        max_budget=2,
        r_best=0.5,
        mechanism=MechanismKind.LADDER,
    )
    no_improve = apply_ladder(holdout_score=0.59, state=state, params=params)
    payload = no_improve.public_payload()
    assert 0.59 not in payload.values()
    assert payload["released_score"] == pytest.approx(0.5)


def test_ladder_params_require_positive_finite_eta() -> None:
    with pytest.raises(ValidationError):
        LadderParams(eta=0.0)
    with pytest.raises(ValidationError):
        LadderParams(eta=math.inf)
    with pytest.raises(ValidationError):
        LadderParams(eta=-0.1)


def test_budget_snapshot_conservation_and_schema() -> None:
    snap = _snapshot(remaining=1, consumed=2, max_budget=3)
    assert snap.schema_version == 1
    with pytest.raises(ValidationError):
        BudgetSnapshot(
            remaining=2,
            consumed=2,
            max_budget=3,
            r_best=None,
            mechanism=MechanismKind.THRESHOLDOUT,
        )
    with pytest.raises(ValidationError):
        BudgetSnapshot(
            remaining=-1,
            consumed=4,
            max_budget=3,
            r_best=None,
            mechanism=MechanismKind.THRESHOLDOUT,
        )


def test_require_finite_rejects_nan_inf() -> None:
    assert require_finite(0.25, what="score") == 0.25
    with pytest.raises(ContractError, match="finite"):
        require_finite(math.nan, what="score")
    with pytest.raises(ContractError, match="finite"):
        require_finite(math.inf, what="score")


def test_candidate_holdout_pass_rate_ignores_visible_and_infra() -> None:
    rows = (
        case_result(case_id="h-0", split="holdout", variant="candidate", passed=True),
        case_result(case_id="h-1", split="holdout", variant="candidate", passed=False),
        case_result(case_id="h-2", split="holdout", variant="candidate", passed=None),
        case_result(case_id="v-0", split="visible", variant="candidate", passed=True),
        case_result(case_id="h-0", split="holdout", variant="baseline", passed=False),
    )
    rate = candidate_holdout_pass_rate(rows)
    assert rate == pytest.approx(0.5)


def test_candidate_holdout_pass_rate_fail_closed_when_empty() -> None:
    with pytest.raises(ContractError, match="unavailable"):
        candidate_holdout_pass_rate(())
    with pytest.raises(ContractError, match="unavailable"):
        candidate_holdout_pass_rate(
            (
                case_result(
                    case_id="v-0", split="visible", variant="candidate", passed=True
                ),
            )
        )


def test_thresholdout_persists_gamma_below_threshold_and_resamples_on_spend() -> None:
    params = ThresholdoutParams(threshold=0.1, sigma=0.05)
    below = _ScriptedNoise([0.01, 0.02])
    first = apply_thresholdout(
        visible_score=0.50,
        holdout_score=0.50,
        state=_snapshot(),
        params=params,
        noise=below,
    )
    assert below.scales == [0.10, 0.20]
    assert first.kind is ReleaseKind.VISIBLE
    assert first.next_threshold_gamma == 0.01
    assert first.budget_consumed_this_query == 0

    again = _ScriptedNoise([0.03])
    second = apply_thresholdout(
        visible_score=0.50,
        holdout_score=0.50,
        state=_snapshot(threshold_gamma=0.01),
        params=params,
        noise=again,
    )
    assert again.scales == [0.20]
    assert second.next_threshold_gamma == 0.01

    over = _ScriptedNoise([0.0, 0.07, 0.11])
    spent = apply_thresholdout(
        visible_score=0.0,
        holdout_score=1.0,
        state=_snapshot(threshold_gamma=0.01),
        params=ThresholdoutParams(threshold=0.0, sigma=0.05),
        noise=over,
    )
    assert over.scales == [0.20, 0.05, 0.10]
    assert spent.kind is ReleaseKind.NOISED_HOLDOUT
    assert spent.released_score == pytest.approx(1.07)
    assert spent.next_threshold_gamma == 0.11
    assert spent.budget_consumed_this_query == 1


def test_public_payload_has_no_holdout_score_field() -> None:
    params = ThresholdoutParams(threshold=0.01, sigma=0.0)
    decision = apply_thresholdout(
        visible_score=0.2,
        holdout_score=0.9,
        state=_snapshot(),
        params=params,
        noise=SeededNoise(seed=1),
    )
    payload = decision.public_payload()
    assert "holdout_score" not in payload
    assert "case_id" not in payload
    assert payload["kind"] == ReleaseKind.NOISED_HOLDOUT.value
