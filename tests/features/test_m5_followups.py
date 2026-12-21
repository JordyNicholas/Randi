"""pytest-bdd steps for M5 cross-review follow-ups P7-P9."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.mcp_support import initialize_request, object_dict

from randi.adapters.mcp_stdio import (
    MAX_JSONRPC_LINE_BYTES,
    PARSE_ERROR,
    McpStdioServer,
)
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.cli import main
from randi.domain.adaptive import MechanismKind, ThresholdoutParams
from randi.domain.errors import ContractError
from randi.domain.infra import BUDGET_SCHEMA_VERSION
from randi.domain.noise import SeededNoise

scenarios("m5_followups.feature")

HOLDOUT_PHRASE = "UNIQUE_HOLDOUT_PHRASE"
HOLDOUT_CASE_ID = "h-secret-99"
VAULT_PATH = "/secret/holdout-vault.jsonl"


@dataclass
class World:
    tmp: Path
    server: McpStdioServer | None = None
    ledger_path: Path | None = None
    responses: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    raw_out: str = ""
    startup_err: str = ""
    startup_code: int = -1
    schema_error: str | None = None


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


def _server(world: World, *, budget: int, score: float) -> McpStdioServer:
    ledger = SqliteBudgetLedger(
        world.tmp / "budget.sqlite",
        max_budget=budget,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    return McpStdioServer(
        ledger=ledger,
        holdout_score=score,
        mechanism=MechanismKind.THRESHOLDOUT,
        thresholdout=ThresholdoutParams(threshold=0.05, sigma=0.0),
        ladder=None,
        noise=SeededNoise(seed=42),
        server_version="0.1.0",
    )


@given("a follow-up MCP server for overlong-line framing")
def mcp_server(world: World) -> None:
    world.server = _server(world, budget=2, score=0.50)


@given("a SQLite budget ledger with max budget 2")
def budget_ledger(world: World) -> None:
    world.ledger_path = world.tmp / "budget.sqlite"
    SqliteBudgetLedger(
        world.ledger_path,
        max_budget=2,
        mechanism=MechanismKind.THRESHOLDOUT,
    )


@given("a RuntimeError that names holdout-vault.jsonl")
def boom_pending(world: World) -> None:
    return


@when("the client sends an overlong line immediately followed by initialize")
def overlong_then_init(world: World) -> None:
    assert world.server is not None
    stdin = BytesIO()
    overlong = b"{" + b"a" * (MAX_JSONRPC_LINE_BYTES + 10)
    stdin.write(overlong + b"\n")
    stdin.write(json.dumps(initialize_request(), ensure_ascii=True).encode() + b"\n")
    stdin.seek(0)
    stdout = BytesIO()
    world.server.serve(stdin, stdout)
    chunk = stdout.getvalue().decode("utf-8")
    world.raw_out += chunk
    world.responses = [
        object_dict(json.loads(line)) for line in chunk.splitlines() if line
    ]


@when("the persisted schema_version column is set to 99")
def tamper_schema(world: World) -> None:
    assert world.ledger_path is not None
    conn = sqlite3.connect(world.ledger_path)
    try:
        conn.execute("UPDATE budget_state SET schema_version = 99 WHERE id = 1")
        conn.commit()
    finally:
        conn.close()
    try:
        SqliteBudgetLedger(
            world.ledger_path,
            max_budget=2,
            mechanism=MechanismKind.THRESHOLDOUT,
        )
    except ContractError as exc:
        world.schema_error = str(exc)
    else:
        world.schema_error = None


@when("randi mcp starts")
def start_mcp_cli(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(_args: object) -> None:
        raise RuntimeError("failed to open holdout-vault.jsonl")

    monkeypatch.setattr("randi.cli.mcp.build_mcp_server", boom)
    world.startup_code = main(
        [
            "mcp",
            "--budget-db",
            str(world.tmp / "b.sqlite"),
            "--mechanism",
            "thresholdout",
            "--max-budget",
            "1",
            "--holdout-score",
            "0.5",
        ]
    )
    world.startup_err = capsys.readouterr().err


@then("the first MCP error code is -32700")
def first_parse_error(world: World) -> None:
    assert object_dict(world.responses[0]["error"])["code"] == PARSE_ERROR


@then("the next response initializes the session")
def second_is_initialize(world: World) -> None:
    assert len(world.responses) == 2
    result = object_dict(world.responses[1]["result"])
    assert "serverInfo" in result


@then("follow-up MCP traffic contains no holdout leaks")
def zero_leak(world: World) -> None:
    blob = world.raw_out + json.dumps(world.responses)
    assert HOLDOUT_PHRASE not in blob
    assert HOLDOUT_CASE_ID not in blob
    assert VAULT_PATH not in blob
    assert "holdout_score" not in blob


@then("reopening the budget ledger fails closed")
def schema_fail_closed(world: World) -> None:
    assert world.schema_error is not None
    assert "schema" in world.schema_error
    assert BUDGET_SCHEMA_VERSION == 3


@then("stderr does not contain holdout-vault.jsonl")
def no_relative_filename(world: World) -> None:
    assert world.startup_code == 2
    assert "holdout-vault.jsonl" not in world.startup_err


@then('stderr contains "internal error"')
def internal_error(world: World) -> None:
    assert "error: internal error" in world.startup_err
