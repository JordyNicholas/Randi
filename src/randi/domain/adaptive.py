"""Adaptive holdout release: Thresholdout and The Ladder (FR-21, ADR 0009).

These functions are pure. Persistence and MCP transport live in adapters.

Honesty: this is the reusable-holdout *mechanism*, not a theorem. Finite
samples, operator-chosen ``sigma`` / ``eta``, and seeded RNG (when selected)
mean we do **not** claim differential-privacy or the papers' generalization
bounds. See ADR 0009.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from enum import StrEnum
from typing import Self

from pydantic import Field, field_validator, model_validator

from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.models import CaseResult, DomainModel
from randi.domain.noise import NoiseFamily, NoiseSource

_SCORE_ABS_MAX = 1_000_000_000.0


class MechanismKind(StrEnum):
    THRESHOLDOUT = "thresholdout"
    LADDER = "ladder"


class ReleaseKind(StrEnum):
    VISIBLE = "visible"
    NOISED_HOLDOUT = "noised_holdout"
    LADDER_BEST = "ladder_best"
    LADDER_IMPROVED = "ladder_improved"
    EXHAUSTED = "exhausted"


class RngKind(StrEnum):
    SEEDED = "seeded"
    CSPRNG = "csprng"


def require_finite(value: float, *, what: str) -> float:
    if not math.isfinite(value):
        raise ContractError(f"{what} must be a finite number")
    if abs(value) > _SCORE_ABS_MAX:
        raise ContractError(f"{what} exceeds bounds")
    return value


class ThresholdoutParams(DomainModel):
    """Paper parameters T and sigma (Dwork et al., arXiv:1506.02629 Algorithm 1)."""

    threshold: float = Field(ge=0)
    sigma: float = Field(ge=0)
    noise_family: NoiseFamily = NoiseFamily.LAPLACE

    @field_validator("threshold", "sigma")
    @classmethod
    def finite_params(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("threshold and sigma must be finite")
        return value


class LadderParams(DomainModel):
    """Step size eta (Blum & Hardt, arXiv:1502.04585). Higher-is-better scores."""

    eta: float = Field(gt=0)

    @field_validator("eta")
    @classmethod
    def finite_eta(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("eta must be a finite number > 0")
        return value


class BudgetSnapshot(DomainModel):
    remaining: int = Field(ge=0)
    consumed: int = Field(ge=0)
    max_budget: int = Field(ge=1)
    r_best: float | None = None
    mechanism: MechanismKind
    last_kind: ReleaseKind | None = None
    last_released_score: float | None = None
    last_improved: bool | None = None

    @field_validator("r_best", "last_released_score")
    @classmethod
    def optional_finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("scores must be finite")
        return value

    @model_validator(mode="after")
    def conservation(self) -> Self:
        if self.remaining + self.consumed != self.max_budget:
            raise ValueError("budget conservation violated")
        return self

    @property
    def exhausted(self) -> bool:
        return self.remaining == 0


class ReleaseDecision(DomainModel):
    """Public adaptive-query result. Never includes a raw holdout score."""

    released_score: float | None = None
    kind: ReleaseKind
    budget_remaining: int = Field(ge=0)
    budget_consumed_this_query: int = Field(ge=0, le=1)
    improved: bool | None = None
    mechanism: MechanismKind
    next_consumed: int = Field(ge=0)
    next_r_best: float | None = None

    @field_validator("released_score", "next_r_best")
    @classmethod
    def optional_finite_scores(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("scores must be finite")
        return value

    def public_payload(self) -> dict[str, object]:
        return {
            "released_score": self.released_score,
            "kind": self.kind.value,
            "budget_remaining": self.budget_remaining,
            "budget_consumed_this_query": self.budget_consumed_this_query,
            "improved": self.improved,
            "mechanism": self.mechanism.value,
        }


def apply_thresholdout(
    *,
    visible_score: float,
    holdout_score: float,
    state: BudgetSnapshot,
    params: ThresholdoutParams,
    noise: NoiseSource,
) -> ReleaseDecision:
    """Reusable holdout (arXiv:1506.02629 Algorithm 1).

    Sample xi ~ Lap(2*sigma) (or N(0, sigma^2) when Gaussian). If
    ``|holdout - visible| <= T + xi``, release the visible score and consume
    nothing. Otherwise consume one budget unit and release holdout + xi'
    with xi' ~ Lap(4*sigma) (or N(0, (2*sigma)^2)). Budget 0 fail-closes
    only on the over-threshold path.
    """
    visible = require_finite(visible_score, what="visible_score")
    holdout = require_finite(holdout_score, what="holdout_score")
    if state.mechanism is not MechanismKind.THRESHOLDOUT:
        raise ContractError("budget mechanism mismatch")

    threshold_scale = 2.0 * params.sigma
    output_scale = 4.0 * params.sigma
    if params.noise_family is NoiseFamily.GAUSSIAN:
        threshold_scale = params.sigma
        output_scale = 2.0 * params.sigma

    xi = noise.sample(family=params.noise_family, scale=threshold_scale)
    gap = abs(holdout - visible)
    if gap <= params.threshold + xi:
        return ReleaseDecision(
            released_score=visible,
            kind=ReleaseKind.VISIBLE,
            budget_remaining=state.remaining,
            budget_consumed_this_query=0,
            improved=None,
            mechanism=MechanismKind.THRESHOLDOUT,
            next_consumed=state.consumed,
            next_r_best=state.r_best,
        )
    if state.remaining < 1:
        raise QueryBudgetExceeded("budget exhausted")
    xi_prime = noise.sample(family=params.noise_family, scale=output_scale)
    released = require_finite(holdout + xi_prime, what="released_score")
    return ReleaseDecision(
        released_score=released,
        kind=ReleaseKind.NOISED_HOLDOUT,
        budget_remaining=state.remaining - 1,
        budget_consumed_this_query=1,
        improved=None,
        mechanism=MechanismKind.THRESHOLDOUT,
        next_consumed=state.consumed + 1,
        next_r_best=state.r_best,
    )


def ladder_floor(score: float, eta: float) -> float:
    """Round toward -inf onto the eta grid so a released value is a lower bound."""
    require_finite(score, what="score")
    require_finite(eta, what="eta")
    if eta <= 0:
        raise ContractError("eta must be a finite number > 0")
    steps = math.floor(score / eta + 1e-12)
    stepped = round(steps * eta, 12)
    return require_finite(stepped, what="released_score")


def apply_ladder(
    *,
    holdout_score: float,
    state: BudgetSnapshot,
    params: LadderParams,
) -> ReleaseDecision:
    """The Ladder (arXiv:1502.04585): reveal a new rounded holdout estimate
    only when it beats ``R_best`` by more than eta. Otherwise return the stored
    ``R_best`` without exposing the candidate's exact holdout score.
    """
    holdout = require_finite(holdout_score, what="holdout_score")
    if state.mechanism is not MechanismKind.LADDER:
        raise ContractError("budget mechanism mismatch")
    rounded = ladder_floor(holdout, params.eta)
    baseline = state.r_best
    beats = baseline is None or holdout > baseline + params.eta
    if not beats:
        if baseline is None:
            raise QueryBudgetExceeded("budget exhausted")
        return ReleaseDecision(
            released_score=baseline,
            kind=ReleaseKind.LADDER_BEST,
            budget_remaining=state.remaining,
            budget_consumed_this_query=0,
            improved=False,
            mechanism=MechanismKind.LADDER,
            next_consumed=state.consumed,
            next_r_best=baseline,
        )
    if state.remaining < 1:
        raise QueryBudgetExceeded("budget exhausted")
    return ReleaseDecision(
        released_score=rounded,
        kind=ReleaseKind.LADDER_IMPROVED,
        budget_remaining=state.remaining - 1,
        budget_consumed_this_query=1,
        improved=True,
        mechanism=MechanismKind.LADDER,
        next_consumed=state.consumed + 1,
        next_r_best=rounded,
    )


def candidate_holdout_pass_rate(results: Sequence[CaseResult]) -> float:
    """Mean of candidate ``passed`` bits on the holdout split. Infra rows skipped."""
    bits: list[float] = []
    for row in results:
        if row.split != "holdout" or row.variant != "candidate":
            continue
        if row.passed is None:
            continue
        bits.append(1.0 if row.passed else 0.0)
    if not bits:
        raise ContractError("holdout aggregate is unavailable")
    return sum(bits) / len(bits)
