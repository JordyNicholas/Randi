"""pytest-bdd steps for pre-declared slices."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import (
    CaseResult,
    GateReport,
    PairedDataset,
    Policy,
    ReasonCode,
    WarningCode,
)

scenarios("predeclared_slices.feature")

FAST = Policy(n_resamples=21, min_cases=30, seed=42)


@dataclass
class World:
    rows: list[CaseResult] = field(default_factory=list[CaseResult])
    policy: Policy = FAST
    report: GateReport | None = None


@pytest.fixture
def world() -> World:
    return World()


@given("paired holdout results that improve overall")
def improving(world: World) -> None:
    world.rows = paired_cases(30, baseline_passed=False, candidate_passed=True)


@given("a declared slice with a clear candidate regression")
def regressing_slice(world: World) -> None:
    world.rows.extend(
        paired_cases(
            20,
            prefix="de",
            baseline_passed=True,
            candidate_passed=False,
            slices=("lang:de",),
        )
    )
    world.policy = FAST.model_copy(update={"slices": ("lang:de",), "min_slice_n": 20})


@given("paired holdout results tagged with a declared improving slice")
def tagged_improving(world: World) -> None:
    world.rows = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        slices=("lang:en",),
    )
    world.policy = FAST.model_copy(update={"slices": ("lang:en",), "min_slice_n": 20})


@given("a declared slice with fewer cases than min_slice_n")
def tiny_slice(world: World) -> None:
    world.rows.extend(
        paired_cases(
            5,
            prefix="tiny",
            baseline_passed=True,
            candidate_passed=True,
            slices=("lang:rare",),
        )
    )
    world.policy = FAST.model_copy(
        update={"slices": ("lang:rare",), "min_slice_n": 20, "strict_slices": False}
    )


@given(
    "a declared slice whose paired valid n is below min_slice_n because of infra errors"
)
def infra_short_slice(world: World) -> None:
    world.rows.extend(
        paired_cases(
            12,
            prefix="de",
            baseline_passed=True,
            candidate_passed=False,
            slices=("lang:de",),
        )
    )
    world.rows.extend(
        paired_cases(
            8,
            prefix="de-infra",
            baseline_passed=None,
            candidate_passed=None,
            baseline_error="timeout",
            candidate_error="timeout",
            slices=("lang:de",),
        )
    )
    world.policy = FAST.model_copy(
        update={"slices": ("lang:de",), "min_slice_n": 20, "strict_slices": False}
    )


@given("undeclared regressing slice tags on some cases")
def undeclared(world: World) -> None:
    world.rows.extend(
        paired_cases(
            20,
            prefix="shop",
            baseline_passed=True,
            candidate_passed=False,
            slices=("posthoc",),
        )
    )


@when("the gate evaluates with that slice")
@when("the gate evaluates with a different declared slice")
def evaluate_default(world: World) -> None:
    if world.policy.slices == ():
        world.policy = FAST.model_copy(
            update={"slices": ("lang:en",), "min_slice_n": 20}
        )
    world.report = evaluate(
        PairedDataset(results=tuple(world.rows)), policy=world.policy
    )


@when("the gate evaluates with that slice and strict_slices false")
def evaluate_lenient(world: World) -> None:
    world.policy = world.policy.model_copy(update={"strict_slices": False})
    world.report = evaluate(
        PairedDataset(results=tuple(world.rows)), policy=world.policy
    )


@when("the gate evaluates with that slice and strict_slices true")
def evaluate_strict(world: World) -> None:
    world.policy = world.policy.model_copy(update={"strict_slices": True})
    world.report = evaluate(
        PairedDataset(results=tuple(world.rows)), policy=world.policy
    )


@then("the slice gate decision is BLOCK")
def is_block(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "BLOCK"


@then("the slice gate decision is APPROVE")
def is_approve(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "APPROVE"


@then("the slice gate decision is INCONCLUSIVE")
def is_inconclusive(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "INCONCLUSIVE"


@then("the reasons include SLICE_REGRESSION")
def has_slice_regression(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.SLICE_REGRESSION in world.report.reasons


@then("the reasons do not include SLICE_REGRESSION")
def no_slice_regression(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.SLICE_REGRESSION not in world.report.reasons


@then("the reasons include SLICE_INSUFFICIENT_N")
def has_insufficient_reason(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.SLICE_INSUFFICIENT_N in world.report.reasons


@then("the warnings include SLICE_INSUFFICIENT_N")
def has_insufficient_warning(world: World) -> None:
    assert world.report is not None
    assert WarningCode.SLICE_INSUFFICIENT_N in world.report.warnings


@then("the slice status is REGRESSION")
def slice_regressed(world: World) -> None:
    assert world.report is not None
    assert world.report.slice_summaries[0].status == "REGRESSION"


@then("the slice status is PASS")
def slice_pass(world: World) -> None:
    assert world.report is not None
    assert world.report.slice_summaries[0].status == "PASS"


@then("the slice status is INSUFFICIENT_N")
def slice_insufficient(world: World) -> None:
    assert world.report is not None
    assert world.report.slice_summaries[0].status == "INSUFFICIENT_N"


@then("the evaluated slice name is the declared name")
def declared_name(world: World) -> None:
    assert world.report is not None
    assert world.report.slice_summaries[0].slice_name == "lang:en"


@then("the slice n_cases equals the paired valid count")
def slice_n_is_pairs(world: World) -> None:
    assert world.report is not None
    assert world.report.slice_summaries[0].n_cases == 12
