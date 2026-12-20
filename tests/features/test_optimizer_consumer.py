"""pytest-bdd steps for the M6 optimizer consumer demo."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest
from examples.optimizer_demo.build_demo import HOLDOUT_PHRASE
from examples.optimizer_demo.run_demo import run_trajectory
from pytest_bdd import given, parsers, scenarios, then, when

scenarios("optimizer_consumer.feature")


@dataclass
class World:
    tmp: Path
    result: dict[str, object] | None = None


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given("the optimizer demo fixtures")
def fixtures(world: World) -> None:
    assert world.tmp.is_dir()


@when("the untrusted optimizer runs the generalize trajectory")
def run_generalize(world: World) -> None:
    world.result = run_trajectory("generalize", tmp=world.tmp, max_budget=2)


@when("the untrusted optimizer runs the overfit trajectory")
def run_overfit(world: World) -> None:
    world.result = run_trajectory(
        "overfit", tmp=world.tmp, max_budget=2, hammer_queries=4
    )


def _result(world: World) -> dict[str, object]:
    assert world.result is not None
    return world.result


def _gate(world: World) -> dict[str, object]:
    gate = _result(world)["gate"]
    assert isinstance(gate, dict)
    return cast(dict[str, object], gate)


@then(parsers.parse('the selected config is "{name}"'))
def selected_config(world: World, name: str) -> None:
    assert _result(world)["selected"] == name


@then(parsers.parse("the visible score is {score:g}"))
def visible_score(world: World, score: float) -> None:
    assert _result(world)["visible_score"] == score


@then("the MCP budget is not exhausted")
def budget_ok(world: World) -> None:
    assert _result(world)["budget_exhausted"] is False


@then("the MCP budget is exhausted")
def budget_dead(world: World) -> None:
    assert _result(world)["budget_exhausted"] is True
    assert _result(world)["budget_remaining"] == 0


@then(parsers.parse('the promotion gate decision is "{decision}"'))
def gate_decision(world: World, decision: str) -> None:
    assert _gate(world)["decision"] == decision


@then(parsers.parse('the gate reasons include "{code}"'))
def gate_reason(world: World, code: str) -> None:
    reasons = _gate(world)["reasons"]
    assert isinstance(reasons, list)
    assert code in reasons


@then(parsers.parse('the gate warnings include "{code}"'))
def gate_warning(world: World, code: str) -> None:
    warnings = _gate(world)["warnings"]
    assert isinstance(warnings, list)
    assert code in warnings


@then("the optimizer output contains no holdout vault text")
def zero_leak(world: World) -> None:
    blob = str(_result(world))
    assert HOLDOUT_PHRASE not in blob
    assert "m6k4r2" not in blob
    assert "holdout_vault" not in blob
    assert "hold-31" not in blob
