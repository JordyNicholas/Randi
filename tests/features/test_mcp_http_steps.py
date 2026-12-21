"""pytest-bdd steps for loopback MCP Streamable HTTP."""

from __future__ import annotations

import json
import socket
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from tests.adapters.test_mcp_http import (
    http_request,
    post_json,
    raw_exchange,
    wait_connection_slots,
)
from tests.mcp_support import (
    initialize_request,
    object_dict,
    object_list,
    tool_call,
    tool_payload,
)

from randi.adapters.mcp_http import MAX_MCP_HTTP_BODY_BYTES, McpHttpService
from randi.adapters.mcp_stdio import McpStdioServer
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.cli import main
from randi.domain.adaptive import MechanismKind, ThresholdoutParams
from randi.domain.noise import SeededNoise

scenarios("mcp_http.feature")

HOLDOUT_PHRASE = "UNIQUE_HOLDOUT_PHRASE"
HOLDOUT_CASE_ID = "h-secret-99"


@dataclass
class World:
    tmp: Path
    service: McpHttpService | None = None
    status: int = 0
    body: dict[str, object] | None = None
    raw: bytes = b""
    headers: dict[str, str] = field(default_factory=dict[str, str])
    blob: str = ""
    exit_code: int = -1
    stderr: str = ""
    consume_outcomes: list[str] = field(default_factory=list[str])
    responses: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    leftover: bytes = b""
    held_sockets: list[socket.socket] = field(default_factory=list[socket.socket])


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@pytest.fixture(autouse=True)
def _stop_http(world: World) -> Iterator[None]:
    yield
    for sock in world.held_sockets:
        sock.close()
    world.held_sockets.clear()
    if world.service is not None:
        world.service.shutdown()


def _mcp(world: World, *, budget: int) -> McpStdioServer:
    ledger = SqliteBudgetLedger(
        world.tmp / "budget.sqlite",
        max_budget=budget,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    return McpStdioServer(
        ledger=ledger,
        holdout_score=0.10,
        mechanism=MechanismKind.THRESHOLDOUT,
        thresholdout=ThresholdoutParams(threshold=0.01, sigma=0.0),
        ladder=None,
        noise=SeededNoise(seed=42),
        server_version="0.1.0",
    )


@given(parsers.parse("a loopback MCP HTTP server with budget {budget:d}"))
def http_server(world: World, budget: int) -> None:
    world.service = McpHttpService(_mcp(world, budget=budget), host="127.0.0.1", port=0)
    world.service.start_background()


@given(
    parsers.parse(
        "a loopback MCP HTTP server with budget {budget:d} and allowed origin {origin}"
    )
)
def http_server_origin(world: World, budget: int, origin: str) -> None:
    world.service = McpHttpService(
        _mcp(world, budget=budget),
        host="127.0.0.1",
        port=0,
        allowed_origins=(origin,),
    )
    world.service.start_background()


@given(
    parsers.parse(
        "a loopback MCP HTTP server with budget {budget:d} "
        "and max connections {limit:d}"
    )
)
def http_server_limited(world: World, budget: int, limit: int) -> None:
    world.service = McpHttpService(
        _mcp(world, budget=budget),
        host="127.0.0.1",
        port=0,
        max_connections=limit,
    )
    world.service.start_background()


def _port(world: World) -> int:
    assert world.service is not None
    return world.service.port


def _record(
    world: World,
    status: int,
    headers: dict[str, str],
    body: dict[str, object] | None,
    raw: bytes = b"",
) -> None:
    world.status = status
    world.headers = headers
    world.body = body
    world.raw = raw
    if body is not None:
        world.responses.append(body)
    world.blob += json.dumps(
        {"status": status, "body": body, "raw": raw.decode("utf-8", "replace")}
    )


@when("the HTTP client initializes the MCP session")
def initialize(world: World) -> None:
    status, headers, body = post_json(_port(world), initialize_request())
    _record(world, status, headers, body)


@when("the HTTP client lists MCP tools")
def list_tools(world: World) -> None:
    status, headers, body = post_json(
        _port(world), {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    )
    _record(world, status, headers, body)


@when("the HTTP client calls budget_status")
def budget_status(world: World) -> None:
    status, headers, body = post_json(_port(world), tool_call(3, "budget_status"))
    _record(world, status, headers, body)


@when("the HTTP client sends GET to /mcp")
def get_mcp(world: World) -> None:
    status, headers, raw = http_request(_port(world), method="GET")
    _record(world, status, headers, None, raw)


@when("the HTTP client sends DELETE to /mcp")
def delete_mcp(world: World) -> None:
    status, headers, raw = http_request(_port(world), method="DELETE")
    _record(world, status, headers, None, raw)


@when("the HTTP client posts with Host evil.com")
def bad_host(world: World) -> None:
    payload = json.dumps(initialize_request()).encode("utf-8")
    status, headers, raw = http_request(
        _port(world),
        method="POST",
        body=payload,
        headers={
            "Host": "evil.com",
            "Content-Type": "application/json",
            "Content-Length": str(len(payload)),
        },
        skip_host=True,
    )
    _record(world, status, headers, None, raw)


@when("the HTTP client posts with Origin http://evil.example")
def bad_origin(world: World) -> None:
    status, headers, body = post_json(
        _port(world),
        initialize_request(),
        extra_headers={"Origin": "http://evil.example"},
    )
    _record(world, status, headers, body)


@when("the HTTP client initializes with Origin http://127.0.0.1:3000")
def good_origin(world: World) -> None:
    status, headers, body = post_json(
        _port(world),
        initialize_request(),
        extra_headers={"Origin": "http://127.0.0.1:3000"},
    )
    _record(world, status, headers, body)


@when("the HTTP client posts with Content-Type text/plain")
def wrong_type(world: World) -> None:
    status, headers, body = post_json(
        _port(world), initialize_request(), content_type="text/plain"
    )
    _record(world, status, headers, body)


@when("the HTTP client posts an oversized Content-Length")
def oversized(world: World) -> None:
    status, headers, raw = http_request(
        _port(world),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(MAX_MCP_HTTP_BODY_BYTES + 1),
        },
    )
    _record(world, status, headers, None, raw)


@when("I start randi mcp HTTP bound to 0.0.0.0")
def bind_unspecified(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.exit_code = main(
        [
            "mcp",
            "--transport",
            "http",
            "--host",
            "0.0.0.0",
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
    captured = capsys.readouterr()
    world.stderr = captured.err
    world.blob += captured.out + captured.err


@when(
    "the HTTP client posts with duplicate Content-Type application/json and text/plain"
)
def duplicate_content_type(world: World) -> None:
    body = json.dumps(initialize_request()).encode("utf-8")
    request = (
        f"POST /mcp HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{_port(world)}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Type: text/plain\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"\r\n"
    ).encode("ascii") + body
    status, headers, raw, leftover = raw_exchange(_port(world), request)
    world.leftover = leftover
    _record(world, status, headers, None, raw)


@when("two HTTP connections are held open")
def hold_two_connections(world: World) -> None:
    assert world.service is not None
    for _ in range(2):
        sock = socket.create_connection(("127.0.0.1", _port(world)), timeout=5)
        sock.sendall(b"POST /mcp HTTP/1.1\r\n")
        world.held_sockets.append(sock)
    wait_connection_slots(world.service, available=0)


@when("the held HTTP connections are released")
def release_held_connections(world: World) -> None:
    assert world.service is not None
    for sock in world.held_sockets:
        sock.close()
    world.held_sockets.clear()
    wait_connection_slots(world.service, available=world.service.max_connections)


@when("a keep-alive POST with disallowed Origin smuggles adaptive_query")
def smuggle_keepalive(world: World) -> None:
    smuggled_body = json.dumps(
        tool_call(99, "adaptive_query", {"visible_score": 0.90})
    ).encode("utf-8")
    inner = (
        f"POST /mcp HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{_port(world)}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(smuggled_body)}\r\n"
        f"\r\n"
    ).encode("ascii") + smuggled_body
    outer = (
        f"POST /mcp HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{_port(world)}\r\n"
        f"Origin: https://evil.example\r\n"
        f"Content-Type: text/plain\r\n"
        f"Content-Length: {len(inner)}\r\n"
        f"Connection: keep-alive\r\n"
        f"\r\n"
    ).encode("ascii") + inner
    status, headers, body, leftover = raw_exchange(_port(world), outer)
    world.leftover = leftover
    world.blob += json.dumps(tool_call(99, "adaptive_query", {"visible_score": 0.90}))
    _record(world, status, headers, None, body)


@then("the connection is closed")
def connection_closed(world: World) -> None:
    assert world.headers.get("Connection") == "close"
    assert world.leftover == b""


@when("eight HTTP clients submit consuming adaptive queries")
def concurrent_consume(world: World) -> None:
    payload = tool_call(2, "adaptive_query", {"visible_score": 0.90})

    def attempt(index: int) -> str:
        call = dict(payload)
        call["id"] = 20 + index
        status, _, body = post_json(_port(world), call)
        assert status == 200
        assert body is not None
        world.blob += json.dumps(body)
        result = object_dict(body["result"])
        if result.get("isError") is True:
            return "exhausted"
        inner = tool_payload(body)
        return "ok" if inner.get("kind") == "noised_holdout" else "other"

    with ThreadPoolExecutor(max_workers=8) as pool:
        world.consume_outcomes = list(pool.map(attempt, range(8)))
    status, headers, body = post_json(_port(world), tool_call(99, "budget_status"))
    _record(world, status, headers, body)


@then(parsers.parse("the HTTP status is {code:d}"))
def http_status(world: World, code: int) -> None:
    assert world.status == code


@then("the listed HTTP tools are budget_status, adaptive_query, and gate_summary")
def listed_tools(world: World) -> None:
    names: set[str] = set()
    for response in world.responses:
        result = response.get("result")
        if result is None:
            continue
        payload = object_dict(result)
        if "tools" not in payload:
            continue
        names = {
            str(object_dict(tool)["name"]) for tool in object_list(payload["tools"])
        }
    assert names == {"budget_status", "adaptive_query", "gate_summary"}


@then(parsers.parse("the HTTP budget remaining is {remaining:d}"))
def budget_remaining(world: World, remaining: int) -> None:
    assert world.body is not None
    payload = tool_payload(world.body)
    assert payload["budget_remaining"] == remaining


@then("HTTP traffic contains no holdout leaks")
def no_http_leaks(world: World) -> None:
    assert HOLDOUT_PHRASE not in world.blob
    assert HOLDOUT_CASE_ID not in world.blob
    assert "Traceback" not in world.blob


@then("no MCP session header is present")
def no_session(world: World) -> None:
    lowered = {key.lower() for key in world.headers}
    assert "mcp-session-id" not in lowered


@then("the MCP HTTP exit code is 2")
def exit_two(world: World) -> None:
    assert world.exit_code == 2


@then("the error mentions loopback")
def mentions_loopback(world: World) -> None:
    assert "loopback" in world.stderr


@then("the MCP HTTP error does not contain a traceback")
def no_traceback(world: World) -> None:
    assert "Traceback" not in world.stderr


@then("exactly one HTTP query consumed budget")
def one_consume(world: World) -> None:
    assert world.consume_outcomes.count("ok") == 1
    assert world.consume_outcomes.count("exhausted") == 7
