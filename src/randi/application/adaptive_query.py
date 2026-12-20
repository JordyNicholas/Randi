"""Submit one adaptive holdout query through a BudgetLedger port."""

from __future__ import annotations

from randi.domain.adaptive import (
    BudgetSnapshot,
    LadderParams,
    MechanismKind,
    ReleaseDecision,
    ThresholdoutParams,
    apply_ladder,
    apply_thresholdout,
)
from randi.domain.errors import ContractError
from randi.domain.noise import NoiseSource
from randi.ports import BudgetLedger


def submit_adaptive_query(
    *,
    ledger: BudgetLedger,
    visible_score: float,
    holdout_score: float,
    thresholdout: ThresholdoutParams | None,
    ladder: LadderParams | None,
    noise: NoiseSource,
) -> ReleaseDecision:
    """Run Thresholdout or Ladder inside the ledger transaction (fail-closed)."""

    def decide(state: BudgetSnapshot) -> ReleaseDecision:
        if state.mechanism is MechanismKind.THRESHOLDOUT:
            if thresholdout is None:
                raise ContractError("invalid request")
            return apply_thresholdout(
                visible_score=visible_score,
                holdout_score=holdout_score,
                state=state,
                params=thresholdout,
                noise=noise,
            )
        if ladder is None:
            raise ContractError("invalid request")
        return apply_ladder(
            holdout_score=holdout_score,
            state=state,
            params=ladder,
        )

    return ledger.transact(decide)
