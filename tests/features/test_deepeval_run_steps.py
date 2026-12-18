"""pytest-bdd steps for DeepEvalRunAdapter."""

from __future__ import annotations

import math
from dataclasses import dataclass

import pytest
from pytest_bdd import given, scenarios, then, when

from randi.adapters.deepeval_run import DeepEvalRunAdapter, MetricSample
from randi.domain.errors import ContractError
from randi.domain.infra import INFRA_ERROR, INFRA_MALFORMED_OUTPUT
from randi.domain.scoring import ScoreOutcome

scenarios("deepeval_run.feature")

HOLDOUT = "SEALED_HOLDOUT_TEXT_MUST_NOT_LEAK"
OUTPUT = "CANDIDATE_RAW_OUTPUT_MUST_NOT_LEAK"


@dataclass
class World:
    adapter: DeepEvalRunAdapter | None = None
    outcome: ScoreOutcome | None = None
    error: ContractError | None = None


@pytest.fixture
def world() -> World:
    return World()


def _pass(actual: str, expected: object) -> MetricSample:
    del actual, expected
    return MetricSample(name="groundedness", score=1.0, success=True, threshold=0.5)


def _nan(actual: str, expected: object) -> MetricSample:
    del actual, expected
    return MetricSample(name="groundedness", score=math.inf, success=True)


def _boom(actual: str, expected: object) -> MetricSample:
    raise RuntimeError(f"leaked {actual} {expected}")


@given("a DeepEval run adapter with an injected passing metric")
def passing_adapter(world: World) -> None:
    world.adapter = DeepEvalRunAdapter(metrics=(_pass,))


@given("a DeepEval run adapter with a non-finite metric")
def nan_adapter(world: World) -> None:
    world.adapter = DeepEvalRunAdapter(metrics=(_nan,))


@given("a DeepEval run adapter whose metric raises")
def boom_adapter(world: World) -> None:
    world.adapter = DeepEvalRunAdapter(metrics=(_boom,))


@given("a DeepEval run adapter without injected metrics")
def missing_adapter(world: World) -> None:
    try:
        world.adapter = DeepEvalRunAdapter()
    except ContractError as exc:
        world.error = exc


@when("the adapter scores a candidate output")
def score(world: World) -> None:
    if world.error is not None:
        return
    assert world.adapter is not None
    try:
        world.outcome = world.adapter.score(OUTPUT.encode("utf-8"), HOLDOUT)
    except ContractError as exc:
        world.error = exc


@then("the score outcome is a pass")
def is_pass(world: World) -> None:
    assert world.outcome is not None
    assert world.outcome.passed is True


@then("the score outcome is malformed_output")
def is_malformed(world: World) -> None:
    assert world.outcome is not None
    assert world.outcome.error == INFRA_MALFORMED_OUTPUT
    assert world.outcome.passed is None


@then("the score outcome is infra_error")
def is_infra(world: World) -> None:
    assert world.outcome is not None
    assert world.outcome.error == INFRA_ERROR
    assert world.outcome.passed is None


@then("the outcome leaks no holdout or candidate text")
def no_leak(world: World) -> None:
    blob = f"{world.outcome} {world.error}"
    assert HOLDOUT not in blob
    assert OUTPUT not in blob


@then("scoring raises a ContractError about the missing deepeval extra")
def missing(world: World) -> None:
    assert world.error is not None
    assert "deepeval is not installed" in str(world.error)
    assert HOLDOUT not in str(world.error)
    assert OUTPUT not in str(world.error)
