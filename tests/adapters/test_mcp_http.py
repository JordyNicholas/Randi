"""Loopback MCP Streamable HTTP: protocol, fail-closed security, budget lock."""

from __future__ import annotations

import http.client
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from tests.mcp_support import (
    initialize_request,
    object_dict,
    object_list,
    tool_call,
    tool_payload,
)

from randi.adapters.mcp_http import (
    MAX_MCP_HTTP_BODY_BYTES,
    McpHttpService,
    content_type_is_json,
    host_header_allowed,
    validate_allowed_origin,
    validate_bind_host,
    validate_port,
)
from randi.adapters.mcp_stdio import McpStdioServer
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import MechanismKind, ThresholdoutParams
from randi.domain.errors import ContractError
from randi.domain.noise import SeededNoise

HOLDOUT_PHRASE = "UNIQUE_HOLDOUT_PHRASE"
HOLDOUT_CASE_ID = "h-secret-99"


def _server(tmp_path: Path, *, max_budget: int = 3) -> McpStdioServer:
    ledger = SqliteBudgetLedger(
        tmp_path / "budget.sqlite",
        max_budget=max_budget,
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


def http_request(
    port: int,
    *,
    method: str,
    path: str = "/mcp",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    skip_host: bool = False,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        header_map = dict(headers or {})
        if skip_host:
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            for key, value in header_map.items():
                conn.putheader(key, value)
            if body is not None and "Content-Length" not in header_map:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
        else:
            conn.request(method, path, body=body, headers=header_map)
        response = conn.getresponse()
        payload = response.read()
        raw_headers = {key: value for key, value in response.getheaders()}
        return response.status, raw_headers, payload
    finally:
        conn.close()


def post_json(
    port: int,
    payload: dict[str, object],
    *,
    extra_headers: dict[str, str] | None = None,
    content_type: str = "application/json",
) -> tuple[int, dict[str, str], dict[str, object] | None]:
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": content_type}
    if extra_headers:
        headers.update(extra_headers)
    status, raw_headers, raw = http_request(
        port, method="POST", body=body, headers=headers
    )
    parsed = object_dict(json.loads(raw.decode("utf-8"))) if raw else None
    return status, raw_headers, parsed


def test_bind_host_port_and_origin_validation() -> None:
    assert validate_bind_host("127.0.0.1") == "127.0.0.1"
    assert validate_bind_host("::1") == "::1"
    for bad in ("0.0.0.0", "::", "localhost", "127.0.0.2", "example.com", ""):
        with pytest.raises(ContractError, match="loopback"):
            validate_bind_host(bad)
    assert validate_port(0) == 0
    assert validate_port(65535) == 65535
    with pytest.raises(ContractError, match="invalid port"):
        validate_port(-1)
    with pytest.raises(ContractError, match="invalid port"):
        validate_port(65536)
    with pytest.raises(ContractError, match="invalid port"):
        validate_port(True)  # type: ignore[arg-type]
    assert validate_allowed_origin("http://127.0.0.1:3000") == "http://127.0.0.1:3000"
    for bad_origin in (
        "http://127.0.0.1:3000/",
        "http://127.0.0.1:3000/path",
        "ftp://127.0.0.1",
        "http://user:pass@127.0.0.1",
        "http://127.0.0.1?x=1",
        "http://127.0.0.1#frag",
        "http://127.0.0.1 ",
        "127.0.0.1",
    ):
        with pytest.raises(ContractError, match="origin"):
            validate_allowed_origin(bad_origin)


def test_host_header_and_content_type_helpers() -> None:
    assert host_header_allowed(
        "127.0.0.1:8765", bound_host="127.0.0.1", bound_port=8765
    )
    assert not host_header_allowed("evil.com", bound_host="127.0.0.1", bound_port=8765)
    assert not host_header_allowed(None, bound_host="127.0.0.1", bound_port=8765)
    assert not host_header_allowed(
        "localhost:8765", bound_host="127.0.0.1", bound_port=8765
    )
    assert host_header_allowed("[::1]:9", bound_host="::1", bound_port=9)
    assert content_type_is_json("application/json")
    assert content_type_is_json("application/json; charset=utf-8")
    assert content_type_is_json("application/json; charset=UTF-8")
    assert not content_type_is_json("text/plain")
    assert not content_type_is_json("application/json; charset=latin1")
    assert not content_type_is_json(None)


def test_http_initialize_tools_list_and_aggregate_call(tmp_path: Path) -> None:
    mcp = _server(tmp_path, max_budget=2)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        status, headers, init = post_json(service.port, initialize_request())
        assert status == 200
        assert headers.get("Content-Type", "").startswith("application/json")
        assert "Mcp-Session-Id" not in {key.title(): key for key in headers}
        assert "mcp-session-id" not in {key.lower() for key in headers}
        assert headers.get("X-Content-Type-Options") == "nosniff"
        assert headers.get("Cache-Control") == "no-store"
        assert init is not None
        listed_status, _, listed = post_json(
            service.port, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        )
        assert listed_status == 200
        assert listed is not None
        tools = object_list(object_dict(listed["result"])["tools"])
        names = {str(object_dict(tool)["name"]) for tool in tools}
        assert names == {"budget_status", "adaptive_query", "gate_summary"}
        call_status, _, call = post_json(service.port, tool_call(3, "budget_status"))
        assert call_status == 200
        assert call is not None
        payload = tool_payload(call)
        assert payload["budget_remaining"] == 2
        blob = json.dumps([init, listed, call])
        assert HOLDOUT_PHRASE not in blob
        assert HOLDOUT_CASE_ID not in blob


def test_get_and_delete_are_method_not_allowed(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        for method in ("GET", "DELETE"):
            status, headers, body = http_request(service.port, method=method)
            assert status == 405
            assert headers.get("Allow") == "POST"
            assert body == b""
            assert "Mcp-Session-Id" not in {key.lower() for key in headers}
        other, _, other_body = http_request(service.port, method="PUT")
        assert other == 405
        assert other_body == b""
        missing, _, missing_body = http_request(
            service.port, method="POST", path="/nope"
        )
        assert missing == 404
        assert missing_body == b""


def test_bad_host_is_forbidden(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        body = json.dumps(initialize_request()).encode("utf-8")
        status, headers, raw = http_request(
            service.port,
            method="POST",
            body=body,
            headers={
                "Host": "evil.com",
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
            },
            skip_host=True,
        )
        assert status == 403
        assert raw == b""
        assert headers.get("X-Content-Type-Options") == "nosniff"
        missing, _, missing_body = http_request(
            service.port,
            method="POST",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
            },
            skip_host=True,
        )
        assert missing == 403
        assert missing_body == b""


def test_origin_allowlist(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    allowed = "http://127.0.0.1:3000"
    with McpHttpService(
        mcp, host="127.0.0.1", port=0, allowed_origins=(allowed,)
    ) as service:
        denied, _, denied_body = post_json(
            service.port,
            initialize_request(),
            extra_headers={"Origin": "http://evil.example"},
        )
        assert denied == 403
        assert denied_body is None
        ok, _, payload = post_json(
            service.port,
            initialize_request(),
            extra_headers={"Origin": allowed},
        )
        assert ok == 200
        assert payload is not None
        absent, _, absent_payload = post_json(
            service.port, {"jsonrpc": "2.0", "id": 2, "method": "ping"}
        )
        assert absent == 200
        assert absent_payload is not None


def test_wrong_content_type_and_oversize_and_chunked(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        wrong, _, wrong_body = post_json(
            service.port, initialize_request(), content_type="text/plain"
        )
        assert wrong == 415
        assert wrong_body is None
        status, _, raw = http_request(
            service.port,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(MAX_MCP_HTTP_BODY_BYTES + 1),
            },
        )
        assert status == 413
        assert raw == b""
        chunked, _, chunked_body = http_request(
            service.port,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Transfer-Encoding": "chunked",
            },
            body=b"{}",
        )
        assert chunked == 411
        assert chunked_body == b""
        missing_len, _, missing_body = http_request(
            service.port,
            method="POST",
            headers={
                "Host": f"127.0.0.1:{service.port}",
                "Content-Type": "application/json",
            },
            skip_host=True,
        )
        assert missing_len == 411
        assert missing_body == b""


def test_notification_returns_accepted(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        post_json(service.port, initialize_request())
        status, headers, raw = http_request(
            service.port,
            method="POST",
            body=b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            headers={"Content-Type": "application/json"},
        )
        assert status == 202
        assert raw == b""
        assert "mcp-session-id" not in {key.lower() for key in headers}


def test_concurrent_http_queries_do_not_overspend(tmp_path: Path) -> None:
    mcp = _server(tmp_path, max_budget=1)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        init_status, _, _init = post_json(service.port, initialize_request())
        assert init_status == 200
        payload = tool_call(2, "adaptive_query", {"visible_score": 0.90})

        def attempt(index: int) -> str:
            call = dict(payload)
            call["id"] = 10 + index
            status, _, body = post_json(service.port, call)
            assert status == 200
            assert body is not None
            result = object_dict(body["result"])
            if result.get("isError") is True:
                return "exhausted"
            inner = tool_payload(body)
            if inner.get("kind") == "noised_holdout":
                return "ok"
            return "other"

        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(attempt, range(8)))
        assert outcomes.count("ok") == 1
        assert outcomes.count("exhausted") == 7
        status, _, status_body = post_json(service.port, tool_call(99, "budget_status"))
        assert status == 200
        assert status_body is not None
        remaining = tool_payload(status_body)
        assert remaining["budget_remaining"] == 0
        assert remaining["budget_consumed"] == 1
        assert remaining["exhausted"] is True
