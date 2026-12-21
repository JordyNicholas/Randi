"""pytest-bdd steps for Holm-Bonferroni guardrails."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import (
    CaseResult,
    GateReport,
    MetricResult,
    PairedDataset,
    Policy,
    ReasonCode,
)

scenarios("holm_guardrails.feature")

FAST = Policy(n_resamples=21, min_cases=30, seed=42)


@dataclass
class World:
    rows: list[CaseResult] = field(default_factory=list[CaseResult])
    policy: Policy = FAST
    report: GateReport | None = None


@pytest.fixture
def world() -> World:
    return World()


def _with_metrics(
    rows: list[CaseResult],
    baseline: tuple[MetricResult, ...],
    candidate: tuple[MetricResult, ...],
) -> list[CaseResult]:
    out: list[CaseResult] = []
    for row in rows:
        metrics = baseline if row.variant == "baseline" else candidate
        out.append(row.model_copy(update={"metrics": metrics}))
    return out


@given("paired holdout results that improve on the primary metric")
def improving_holdout(world: World) -> None:
    world.rows = paired_cases(30, baseline_passed=False, candidate_passed=True)


@given("five named guardrail metrics of which one regresses")
def mixed_guardrails(world: World) -> None:
    nulls = tuple(MetricResult(name=f"g{i}", score=1.0) for i in range(4))
    base = (*nulls, MetricResult(name="grounding", score=1.0))
    cand = (*nulls, MetricResult(name="grounding", score=0.0))
    world.rows = _with_metrics(world.rows, base, cand)
    world.policy = FAST.model_copy(
        update={"guardrail_metrics": ("g0", "g1", "g2", "g3", "grounding")}
    )


@given("five named guardrail metrics that are unchanged")
def null_guardrails(world: World) -> None:
    metrics = tuple(MetricResult(name=f"g{i}", score=0.5) for i in range(5))
    world.rows = _with_metrics(world.rows, metrics, metrics)
    world.policy = FAST.model_copy(
        update={"guardrail_metrics": tuple(f"g{i}" for i in range(5))}
    )


@when("the gate evaluates with those guardrail metrics")
def evaluate_gate(world: World) -> None:
    world.report = evaluate(
        PairedDataset(results=tuple(world.rows)), policy=world.policy
    )


@then("the guardrail family decision is BLOCK")
def decision_block(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "BLOCK"


@then("the guardrail family decision is APPROVE")
def decision_approve(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "APPROVE"


@then("the reasons include GUARD_REGRESSION")
def has_guard_regression(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.GUARD_REGRESSION in world.report.reasons


@then("the reasons do not include GUARD_REGRESSION")
def no_guard_regression(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.GUARD_REGRESSION not in world.report.reasons


@then("the regressing guardrail status is REGRESSION")
def grounding_regressed(world: World) -> None:
    assert world.report is not None
    by_name = {item.name: item for item in world.report.guardrails}
    assert by_name["grounding"].status == "REGRESSION"


@then("the null guardrails have status PASS")
def nulls_pass(world: World) -> None:
    assert world.report is not None
    for item in world.report.guardrails:
        if item.name != "grounding":
            assert item.status == "PASS"


@then("every guardrail status is PASS")
def all_pass(world: World) -> None:
    assert world.report is not None
    assert world.report.guardrails
    assert all(item.status == "PASS" for item in world.report.guardrails)
