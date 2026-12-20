"""pytest-bdd steps for MCP persistence across process restarts."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import pytest
from examples.optimizer_demo.mcp_client import StdioMcpClient
from examples.optimizer_demo.run_demo import start_mcp
from pytest_bdd import given, scenarios, then, when
from tests.qa.support import HOLDOUT_PLAINTEXT, assert_zero_leak

from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import MechanismKind

scenarios("mcp_persistent_lifecycle.feature")

HOLDOUT_SCORE = 0.10


@dataclass
class World:
    tmp: Path
    db: Path | None = None
    traces: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    blob: str = ""


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


def _session(world: World) -> StdioMcpClient:
    assert world.db is not None
    proc = start_mcp(
        budget_db=world.db,
        holdout_score=HOLDOUT_SCORE,
        max_budget=1,
        threshold=0.0,
        sigma=0.0,
    )
    client = StdioMcpClient(proc, timeout_seconds=5.0)
    return client


@given("a persistent MCP budget database with max budget 1")
def budget_db(world: World) -> None:
    world.db = world.tmp / "budget.sqlite"
    SqliteBudgetLedger(
        world.db,
        max_budget=1,
        mechanism=MechanismKind.THRESHOLDOUT,
    )


@when("the client initializes and exhausts the adaptive query budget")
def exhaust(world: World) -> None:
    client = _session(world)
    try:
        init = client.initialize()
        world.traces.append(init)
        first = client.adaptive_query(0.99)
        world.traces.append(first)
        second = client.adaptive_query(0.99)
        world.traces.append(second)
        summary = client.gate_summary()
        world.traces.append(summary)
        world.blob += str(world.traces)
        assert first.get("isError") is False
        assert second.get("isError") is True
    finally:
        client.close()


@then("gate_summary reports the budget is exhausted")
def summary_exhausted(world: World) -> None:
    summary = world.traces[-1]
    assert bool(summary.get("exhausted")) is True
    assert int(cast(int, summary["budget_remaining"])) == 0


@then("MCP client traffic contains no holdout leaks")
def no_leaks(world: World) -> None:
    assert_zero_leak(world.blob)
    assert HOLDOUT_PLAINTEXT not in world.blob


@when("the MCP server restarts against the same database")
def restart(world: World) -> None:
    client = _session(world)
    try:
        client.initialize()
        status = client.budget_status()
        world.traces.append(status)
        world.blob += str(status)
    finally:
        client.close()


@then("budget_status still reports the budget is exhausted")
def still_exhausted(world: World) -> None:
    status = world.traces[-1]
    assert bool(status.get("exhausted")) is True
    assert int(cast(int, status["budget_remaining"])) == 0
