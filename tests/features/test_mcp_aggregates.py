"""pytest-bdd steps for MCP aggregate-only adaptive holdout (M5)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from tests.mcp_support import object_dict, object_list
from tests.mcp_support import tool_payload as parse_tool

from randi.adapters.mcp_stdio import McpStdioServer
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import LadderParams, MechanismKind, ThresholdoutParams
from randi.domain.noise import SeededNoise

scenarios("mcp_aggregates.feature")

HOLDOUT_PHRASE = "UNIQUE_HOLDOUT_PHRASE"
HOLDOUT_CASE_ID = "h-secret-99"
VAULT_PATH = "/secret/holdout-vault.jsonl"


@dataclass
class World:
    tmp: Path
    server: McpStdioServer | None = None
    requests: list[dict[str, object] | bytes] = field(
        default_factory=list[dict[str, object] | bytes]
    )
    responses: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    raw_out: str = ""
    next_id: int = 1


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


def _flush(world: World) -> None:
    assert world.server is not None
    stdin = BytesIO()
    for item in world.requests:
        if isinstance(item, bytes):
            stdin.write(item if item.endswith(b"\n") else item + b"\n")
        else:
            stdin.write((json.dumps(item, ensure_ascii=True) + "\n").encode("utf-8"))
    stdin.seek(0)
    stdout = BytesIO()
    world.server.serve(stdin, stdout)
    chunk = stdout.getvalue().decode("utf-8")
    world.raw_out += chunk
    world.responses.extend(
        object_dict(json.loads(line)) for line in chunk.splitlines() if line
    )
    world.requests = []


@given(
    parsers.parse(
        "an MCP server using thresholdout with budget {budget:d} "
        "and holdout score {score:g}"
    )
)
def thresholdout_server(world: World, budget: int, score: float) -> None:
    ledger = SqliteBudgetLedger(
        world.tmp / "budget.sqlite",
        max_budget=budget,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    world.server = McpStdioServer(
        ledger=ledger,
        holdout_score=score,
        mechanism=MechanismKind.THRESHOLDOUT,
        thresholdout=ThresholdoutParams(threshold=0.05, sigma=0.0),
        ladder=None,
        noise=SeededNoise(seed=42),
        server_version="0.1.0",
    )


@given(
    parsers.parse(
        "an MCP server using ladder with budget {budget:d} eta {eta:g} "
        "and holdout score {score:g}"
    )
)
def ladder_server(world: World, budget: int, eta: float, score: float) -> None:
    ledger = SqliteBudgetLedger(
        world.tmp / "budget.sqlite",
        max_budget=budget,
        mechanism=MechanismKind.LADDER,
    )
    world.server = McpStdioServer(
        ledger=ledger,
        holdout_score=score,
        mechanism=MechanismKind.LADDER,
        thresholdout=None,
        ladder=LadderParams(eta=eta),
        noise=SeededNoise(seed=42),
        server_version="0.1.0",
    )


@when("the client initializes the MCP session")
def initialize(world: World) -> None:
    world.requests.append(
        {
            "jsonrpc": "2.0",
            "id": world.next_id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "bdd", "version": "0"},
            },
        }
    )
    world.next_id += 1
    _flush(world)


@when("the client lists MCP tools")
def list_tools(world: World) -> None:
    world.requests.append(
        {"jsonrpc": "2.0", "id": world.next_id, "method": "tools/list"}
    )
    world.next_id += 1
    _flush(world)


@when("the client calls budget_status")
def budget_status(world: World) -> None:
    world.requests.append(
        {
            "jsonrpc": "2.0",
            "id": world.next_id,
            "method": "tools/call",
            "params": {"name": "budget_status", "arguments": {}},
        }
    )
    world.next_id += 1
    _flush(world)


@when(parsers.parse("the client submits visible score {score:g}"))
def adaptive_query(world: World, score: float) -> None:
    world.requests.append(
        {
            "jsonrpc": "2.0",
            "id": world.next_id,
            "method": "tools/call",
            "params": {
                "name": "adaptive_query",
                "arguments": {"visible_score": score},
            },
        }
    )
    world.next_id += 1
    _flush(world)


@when("the client sends a hostile adaptive_query with vault path and case id")
def hostile_query(world: World) -> None:
    world.requests.append(
        {
            "jsonrpc": "2.0",
            "id": world.next_id,
            "method": "tools/call",
            "params": {
                "name": "adaptive_query",
                "arguments": {
                    "visible_score": 0.4,
                    "vault": VAULT_PATH,
                    "case_id": HOLDOUT_CASE_ID,
                    "prompt": HOLDOUT_PHRASE,
                    "holdout_score": 0.99,
                },
            },
        }
    )
    world.next_id += 1
    _flush(world)


@when("the client sends malformed JSON")
def malformed_json(world: World) -> None:
    world.requests.append(b"{not-json")
    _flush(world)


@then("the MCP session is initialized")
def session_initialized(world: World) -> None:
    found = False
    for item in world.responses:
        result = item.get("result")
        if isinstance(result, dict) and "serverInfo" in result:
            found = True
    assert found


@then("the listed tools are budget_status, adaptive_query, and gate_summary")
def tools_listed(world: World) -> None:
    listed: set[str] = set()
    for item in world.responses:
        result = item.get("result")
        if result is None:
            continue
        try:
            typed = object_dict(result)
        except AssertionError:
            continue
        if "tools" in typed:
            tools = object_list(typed["tools"])
            listed = {str(object_dict(tool)["name"]) for tool in tools}
    assert listed == {"budget_status", "adaptive_query", "gate_summary"}


@then(parsers.parse("the budget remaining is {remaining:d}"))
def budget_remaining(world: World, remaining: int) -> None:
    found = False
    for item in world.responses:
        result = item.get("result")
        if not isinstance(result, dict) or "content" not in result:
            continue
        payload = parse_tool(item)
        if "budget_remaining" in payload:
            assert payload["budget_remaining"] == remaining
            found = True
    assert found


@then(parsers.parse('the released kind is "{kind}"'))
def released_kind(world: World, kind: str) -> None:
    payload = parse_tool(world.responses[-1])
    assert payload["kind"] == kind


@then(parsers.parse("the released score is {score:g}"))
def released_score(world: World, score: float) -> None:
    payload = parse_tool(world.responses[-1])
    assert payload["released_score"] == pytest.approx(score)


@then("the last tool result is a budget exhausted error")
def budget_exhausted(world: World) -> None:
    result = object_dict(world.responses[-1]["result"])
    assert result["isError"] is True
    content = object_list(result["content"])
    assert object_dict(content[0])["text"] == "budget exhausted"


@then(parsers.parse("the MCP error code is {code:d}"))
def error_code(world: World, code: int) -> None:
    assert object_dict(world.responses[-1]["error"])["code"] == code


@then("MCP traffic contains no holdout leaks")
def zero_leak(world: World) -> None:
    blob = world.raw_out + json.dumps(world.responses)
    assert HOLDOUT_PHRASE not in blob
    assert HOLDOUT_CASE_ID not in blob
    assert VAULT_PATH not in blob
    assert "holdout_score" not in blob
    assert "UNIQUE_HOLDOUT" not in blob


@then(parsers.parse("the payload does not contain {value:g}"))
def payload_excludes(world: World, value: float) -> None:
    payload = parse_tool(world.responses[-1])
    assert value not in payload.values()
