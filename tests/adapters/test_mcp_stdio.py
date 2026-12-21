"""Stdio JSON-RPC 2.0 MCP server: protocol, aggregates, zero-leak."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import pytest
from tests.mcp_support import (
    exchange_mcp,
    initialize_request,
    object_dict,
    object_list,
    tool_call,
    tool_payload,
)

from randi.adapters.mcp_stdio import (
    DRAIN_CHUNK,
    INVALID_PARAMS,
    INVALID_REQUEST,
    MAX_JSONRPC_LINE_BYTES,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    McpStdioServer,
    drain_overlong_line,
)
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import LadderParams, MechanismKind, ThresholdoutParams
from randi.domain.noise import SeededNoise

HOLDOUT_PHRASE = "UNIQUE_HOLDOUT_PHRASE"
HOLDOUT_CASE_ID = "h-secret-99"


def _server(
    tmp_path: Path,
    *,
    mechanism: MechanismKind = MechanismKind.THRESHOLDOUT,
    max_budget: int = 3,
    holdout_score: float = 0.50,
    threshold: float = 0.05,
    eta: float = 0.05,
) -> McpStdioServer:
    ledger = SqliteBudgetLedger(
        tmp_path / "budget.sqlite",
        max_budget=max_budget,
        mechanism=mechanism,
    )
    thresholdout = (
        ThresholdoutParams(threshold=threshold, sigma=0.0)
        if mechanism is MechanismKind.THRESHOLDOUT
        else None
    )
    ladder = LadderParams(eta=eta) if mechanism is MechanismKind.LADDER else None
    return McpStdioServer(
        ledger=ledger,
        holdout_score=holdout_score,
        mechanism=mechanism,
        thresholdout=thresholdout,
        ladder=ladder,
        noise=SeededNoise(seed=42),
        server_version="0.1.0",
    )


def test_initialize_tools_list_and_ping(tmp_path: Path) -> None:
    server = _server(tmp_path)
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        ],
    )
    init = object_dict(responses[0]["result"])
    assert object_dict(init["serverInfo"])["name"] == "randi"
    assert init["protocolVersion"] == "2024-11-05"
    ping = object_dict(responses[1]["result"])
    assert ping == {}
    listed = object_dict(responses[2]["result"])
    tools = object_list(listed["tools"])
    names = {str(object_dict(tool)["name"]) for tool in tools}
    assert names == {"budget_status", "adaptive_query", "gate_summary"}
    for tool in tools:
        schema = object_dict(object_dict(tool)["inputSchema"])
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False


def test_thresholdout_visible_release_and_budget_status(tmp_path: Path) -> None:
    server = _server(tmp_path, holdout_score=0.51, threshold=0.05, max_budget=2)
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            tool_call(2, "adaptive_query", {"visible_score": 0.50}),
            tool_call(3, "budget_status"),
        ],
    )
    payload = tool_payload(responses[1])
    assert payload["kind"] == "visible"
    assert payload["released_score"] == 0.50
    assert payload["budget_consumed_this_query"] == 0
    status = tool_payload(responses[2])
    assert status["budget_remaining"] == 2
    assert status["exhausted"] is False
    assert "holdout_score" not in payload
    assert "holdout_score" not in status


def test_thresholdout_budget_exhaustion_is_fail_closed(tmp_path: Path) -> None:
    server = _server(tmp_path, holdout_score=0.10, threshold=0.01, max_budget=1)
    over = tool_call(2, "adaptive_query", {"visible_score": 0.90})
    second = tool_call(3, "adaptive_query", {"visible_score": 0.90})
    responses = exchange_mcp(server, [initialize_request(), over, second])
    first = tool_payload(responses[1])
    assert first["kind"] == "noised_holdout"
    assert first["budget_remaining"] == 0
    result = object_dict(responses[2]["result"])
    assert result["isError"] is True
    content = object_list(result["content"])
    text = object_dict(content[0])["text"]
    assert text == "budget exhausted"
    blob = json.dumps(responses)
    assert HOLDOUT_PHRASE not in blob
    assert HOLDOUT_CASE_ID not in blob
    assert "holdout_score" not in blob


def test_ladder_hides_non_improving_holdout(tmp_path: Path) -> None:
    server = _server(
        tmp_path,
        mechanism=MechanismKind.LADDER,
        holdout_score=0.73,
        max_budget=2,
        eta=0.05,
    )
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            tool_call(2, "adaptive_query", {"visible_score": 0.99}),
        ],
    )
    payload = tool_payload(responses[1])
    assert payload["kind"] == "ladder_improved"
    assert payload["released_score"] == pytest.approx(0.70)
    assert payload["improved"] is True
    assert 0.73 not in payload.values()


def test_zero_leak_on_errors_and_success(tmp_path: Path) -> None:
    server = _server(tmp_path, holdout_score=0.42)
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            tool_call(
                2,
                "adaptive_query",
                {
                    "visible_score": 0.4,
                    "holdout_score": 0.42,
                    "case_id": HOLDOUT_CASE_ID,
                    "vault": "/secret/vault.jsonl",
                    "prompt": HOLDOUT_PHRASE,
                },
            ),
            tool_call(3, "gate_summary"),
        ],
    )
    blob = json.dumps(responses)
    assert HOLDOUT_PHRASE not in blob
    assert HOLDOUT_CASE_ID not in blob
    assert "/secret/vault.jsonl" not in blob
    assert "holdout_score" not in blob
    error = object_dict(responses[1]["error"])
    assert error["code"] == INVALID_PARAMS
    summary = tool_payload(responses[2])
    assert "case_id" not in summary


def test_deeply_nested_json_does_not_crash_the_server(tmp_path: Path) -> None:
    server = _server(tmp_path)
    nested = b"[" * 2000 + b"]" * 2000
    stdin = BytesIO(nested + b"\n")
    stdout = BytesIO()
    server.serve(stdin, stdout)
    lines = stdout.getvalue().decode("utf-8").splitlines()
    assert lines
    response = object_dict(json.loads(lines[0]))
    error = object_dict(response["error"])
    assert error["code"] in {PARSE_ERROR, INVALID_REQUEST}
    blob = stdout.getvalue().decode("utf-8")
    assert "Traceback" not in blob
    assert "RecursionError" not in blob


def test_json_loads_recursion_error_is_parse_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_loads = json.loads

    def boom(_text: str, **_kwargs: object) -> object:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr("randi.adapters.artifact_import.json.loads", boom)
    server = _server(tmp_path)
    stdin = BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
    stdout = BytesIO()
    server.serve(stdin, stdout)
    response = object_dict(original_loads(stdout.getvalue().decode().splitlines()[0]))
    assert object_dict(response["error"])["code"] == PARSE_ERROR
    assert "Traceback" not in stdout.getvalue().decode("utf-8")


def test_malformed_json_unknown_method_unknown_tool(tmp_path: Path) -> None:
    server = _server(tmp_path)
    stdin = BytesIO()
    stdin.write(b"{not json\n")
    stdin.write(
        json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        ).encode()
        + b"\n"
    )
    stdin.write(
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "no/such"}).encode() + b"\n"
    )
    stdin.write(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "explode", "arguments": {}},
            }
        ).encode()
        + b"\n"
    )
    stdin.seek(0)
    stdout = BytesIO()
    server.serve(stdin, stdout)
    responses = [
        object_dict(json.loads(line))
        for line in stdout.getvalue().decode().splitlines()
    ]
    assert object_dict(responses[0]["error"])["code"] == PARSE_ERROR
    assert object_dict(responses[2]["error"])["code"] == METHOD_NOT_FOUND
    assert object_dict(responses[3]["error"])["code"] == INVALID_PARAMS
    assert "explode" not in json.dumps(responses[3]["error"])


def test_tools_before_initialize_rejected(tmp_path: Path) -> None:
    server = _server(tmp_path)
    responses = exchange_mcp(
        server,
        [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}],
    )
    assert object_dict(responses[0]["error"])["code"] == INVALID_REQUEST


def test_oversized_line_is_parse_error(tmp_path: Path) -> None:
    server = _server(tmp_path)
    stdin = BytesIO()
    stdin.write(b"{" + b"a" * (MAX_JSONRPC_LINE_BYTES + 10) + b"}\n")
    stdin.seek(0)
    stdout = BytesIO()
    server.serve(stdin, stdout)
    response = object_dict(json.loads(stdout.getvalue().decode().splitlines()[0]))
    assert object_dict(response["error"])["code"] == PARSE_ERROR
    assert len(stdout.getvalue()) < 10_000


def test_nan_visible_score_rejected(tmp_path: Path) -> None:
    server = _server(tmp_path)
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            tool_call(2, "adaptive_query", {"visible_score": "NaN"}),
        ],
    )
    assert object_dict(responses[1]["error"])["code"] == INVALID_PARAMS


def test_boolean_and_string_visible_score_rejected(tmp_path: Path) -> None:
    server = _server(tmp_path)
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            tool_call(2, "adaptive_query", {"visible_score": True}),
            tool_call(3, "adaptive_query", {"visible_score": "0.5"}),
        ],
    )
    assert object_dict(responses[1]["error"])["code"] == INVALID_PARAMS
    assert object_dict(responses[2]["error"])["code"] == INVALID_PARAMS


def test_non_spec_jsonrpc_id_is_invalid_request(tmp_path: Path) -> None:
    server = _server(tmp_path)
    responses = exchange_mcp(
        server,
        [
            {"jsonrpc": "2.0", "id": {"nested": True}, "method": "ping"},
            {"jsonrpc": "2.0", "id": True, "method": "ping"},
            {"jsonrpc": "2.0", "id": ["x"], "method": "ping"},
        ],
    )
    assert len(responses) == 3
    for item in responses:
        error = object_dict(item["error"])
        assert error["code"] == INVALID_REQUEST
        assert item["id"] is None


def test_oversized_line_without_newline_is_parse_error(tmp_path: Path) -> None:
    server = _server(tmp_path)
    stdin = BytesIO()
    stdin.write(b"{" + b"a" * (MAX_JSONRPC_LINE_BYTES + 10_000))
    stdin.seek(0)
    stdout = BytesIO()
    server.serve(stdin, stdout)
    response = object_dict(json.loads(stdout.getvalue().decode().splitlines()[0]))
    assert object_dict(response["error"])["code"] == PARSE_ERROR
    assert len(stdout.getvalue()) < 10_000


def test_overlong_line_does_not_swallow_the_next_jsonrpc_request(
    tmp_path: Path,
) -> None:
    """P7: drain must stop at the first newline, not read(chunk) past it."""
    server = _server(tmp_path)
    stdin = BytesIO()
    overlong = b"{" + b"a" * (MAX_JSONRPC_LINE_BYTES + 10)
    stdin.write(overlong + b"\n")
    stdin.write(json.dumps(initialize_request(), ensure_ascii=True).encode() + b"\n")
    stdin.seek(0)
    stdout = BytesIO()
    server.serve(stdin, stdout)
    responses = [
        object_dict(json.loads(line))
        for line in stdout.getvalue().decode().splitlines()
    ]
    assert len(responses) == 2
    assert object_dict(responses[0]["error"])["code"] == PARSE_ERROR
    result = object_dict(responses[1]["result"])
    assert "serverInfo" in result
    assert object_dict(result["serverInfo"])["name"] == "randi"


def test_drain_overlong_line_stops_at_crlf_and_preserves_rest() -> None:
    rest = b"abc\r\n" + b'{"ok":true}\n'
    buf = BytesIO(rest)
    drain_overlong_line(buf)
    assert buf.read() == b'{"ok":true}\n'


def test_drain_overlong_line_multi_chunk_tail() -> None:
    rest = b"x" * (DRAIN_CHUNK + 10) + b"\nNEXT"
    buf = BytesIO(rest)
    drain_overlong_line(buf)
    assert buf.read() == b"NEXT"


def test_drain_overlong_line_eof_without_newline() -> None:
    buf = BytesIO(b"x" * 100)
    drain_overlong_line(buf)
    assert buf.read() == b""


def test_overlong_crlf_line_does_not_swallow_the_next_jsonrpc_request(
    tmp_path: Path,
) -> None:
    server = _server(tmp_path)
    stdin = BytesIO()
    overlong = b"{" + b"a" * (MAX_JSONRPC_LINE_BYTES + 10)
    stdin.write(overlong + b"\r\n")
    stdin.write(json.dumps(initialize_request(), ensure_ascii=True).encode() + b"\n")
    stdin.seek(0)
    stdout = BytesIO()
    server.serve(stdin, stdout)
    responses = [
        object_dict(json.loads(line))
        for line in stdout.getvalue().decode().splitlines()
    ]
    assert len(responses) == 2
    assert object_dict(responses[0]["error"])["code"] == PARSE_ERROR
    result = object_dict(responses[1]["result"])
    assert object_dict(result["serverInfo"])["name"] == "randi"


def test_overlong_multi_chunk_tail_does_not_swallow_the_next_jsonrpc_request(
    tmp_path: Path,
) -> None:
    server = _server(tmp_path)
    stdin = BytesIO()
    head = b"{" + b"a" * (MAX_JSONRPC_LINE_BYTES + 1)
    tail = b"b" * (DRAIN_CHUNK + 50) + b"\n"
    stdin.write(head + tail)
    stdin.write(json.dumps(initialize_request(), ensure_ascii=True).encode() + b"\n")
    stdin.seek(0)
    stdout = BytesIO()
    server.serve(stdin, stdout)
    responses = [
        object_dict(json.loads(line))
        for line in stdout.getvalue().decode().splitlines()
    ]
    assert len(responses) == 2
    assert object_dict(responses[0]["error"])["code"] == PARSE_ERROR
    result = object_dict(responses[1]["result"])
    assert "serverInfo" in result


def test_budget_zero_rejects_exact_match_visible_score(tmp_path: Path) -> None:
    server = _server(tmp_path, holdout_score=0.50, threshold=0.05, max_budget=1)
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            tool_call(2, "adaptive_query", {"visible_score": 0.90}),
            tool_call(3, "adaptive_query", {"visible_score": 0.50}),
        ],
    )
    first = tool_payload(responses[1])
    assert first["kind"] == "noised_holdout"
    result = object_dict(responses[2]["result"])
    assert result["isError"] is True
    content = object_list(result["content"])
    assert object_dict(content[0])["text"] == "budget exhausted"
