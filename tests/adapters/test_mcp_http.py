"""Loopback MCP Streamable HTTP: protocol, fail-closed security, budget lock."""

from __future__ import annotations

import contextlib
import http.client
import json
import socket
import threading
import time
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
from randi.adapters.mcp_stdio import PARSE_ERROR, McpStdioServer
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
    host: str = "127.0.0.1",
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection(host, port, timeout=5)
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
    host: str = "127.0.0.1",
) -> tuple[int, dict[str, str], dict[str, object] | None]:
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": content_type}
    if extra_headers:
        headers.update(extra_headers)
    status, raw_headers, raw = http_request(
        port, method="POST", body=body, headers=headers, host=host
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


def _read_http_response(sock: socket.socket) -> tuple[int, dict[str, str], bytes]:
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    header_blob, _, rest = buf.partition(b"\r\n\r\n")
    status_line = header_blob.split(b"\r\n", 1)[0].decode("latin-1")
    status = int(status_line.split()[1])
    headers: dict[str, str] = {}
    for line in header_blob.split(b"\r\n")[1:]:
        if b":" not in line:
            continue
        key, value = line.split(b":", 1)
        headers[key.decode("latin-1")] = value.decode("latin-1").strip()
    length = int(headers.get("Content-Length", "0"))
    body = rest
    while len(body) < length:
        chunk = sock.recv(length - len(body))
        if not chunk:
            break
        body += chunk
    return status, headers, body[:length]


def raw_exchange(
    port: int,
    request: bytes,
    *,
    host: str = "127.0.0.1",
) -> tuple[int, dict[str, str], bytes, bytes]:
    sock = socket.create_connection((host, port), timeout=5)
    try:
        sock.sendall(request)
        status, headers, body = _read_http_response(sock)
        leftover = b""
        sock.settimeout(1.0)
        try:
            leftover = sock.recv(4096)
        except TimeoutError:
            leftover = b"TIMEOUT"
        return status, headers, body, leftover
    finally:
        sock.close()


def _ipv6_loopback_available() -> bool:
    try:
        probe = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        probe.bind(("::1", 0))
        probe.close()
        return True
    except OSError:
        return False


def _post_header_list(
    port: int,
    header_pairs: list[tuple[str, str]],
    body: bytes = b"{}",
    *,
    skip_host: bool = True,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.putrequest("POST", "/mcp", skip_host=skip_host, skip_accept_encoding=True)
        for key, value in header_pairs:
            conn.putheader(key, value)
        if not any(key.lower() == "content-length" for key, _value in header_pairs):
            conn.putheader("Content-Length", str(len(body)))
        conn.endheaders(body)
        response = conn.getresponse()
        payload = response.read()
        raw_headers = {key: value for key, value in response.getheaders()}
        return response.status, raw_headers, payload
    finally:
        conn.close()


def test_keepalive_origin_reject_does_not_desync(tmp_path: Path) -> None:
    mcp = _server(tmp_path, max_budget=1)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        post_json(service.port, initialize_request())
        smuggled_body = json.dumps(
            tool_call(99, "adaptive_query", {"visible_score": 0.90})
        ).encode("utf-8")
        inner = (
            f"POST /mcp HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{service.port}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(smuggled_body)}\r\n"
            f"\r\n"
        ).encode("ascii") + smuggled_body
        outer = (
            f"POST /mcp HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{service.port}\r\n"
            f"Origin: https://evil.example\r\n"
            f"Content-Type: text/plain\r\n"
            f"Content-Length: {len(inner)}\r\n"
            f"Connection: keep-alive\r\n"
            f"\r\n"
        ).encode("ascii") + inner
        status, headers, body, leftover = raw_exchange(service.port, outer)
        assert status == 403
        assert headers.get("Connection") == "close"
        assert body == b""
        assert leftover == b""
        status_body_status, _, status_body = post_json(
            service.port, tool_call(7, "budget_status")
        )
        assert status_body_status == 200
        assert status_body is not None
        remaining = tool_payload(status_body)
        assert remaining["budget_remaining"] == 1
        assert remaining["budget_consumed"] == 0


def test_duplicate_security_headers_are_rejected(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(
        mcp, host="127.0.0.1", port=0, allowed_origins=("http://127.0.0.1:3000",)
    ) as service:
        host = f"127.0.0.1:{service.port}"
        dup_host, _, dup_host_body = _post_header_list(
            service.port,
            [
                ("Host", host),
                ("Host", "evil.com"),
                ("Content-Type", "application/json"),
            ],
        )
        assert dup_host == 403
        assert dup_host_body == b""
        dup_origin, origin_headers, dup_origin_body = _post_header_list(
            service.port,
            [
                ("Host", host),
                ("Origin", "http://127.0.0.1:3000"),
                ("Origin", "https://evil.example"),
                ("Content-Type", "application/json"),
            ],
        )
        assert dup_origin == 403
        assert origin_headers.get("Connection") == "close"
        assert dup_origin_body == b""
        dup_len, _, dup_len_body = _post_header_list(
            service.port,
            [
                ("Host", host),
                ("Content-Type", "application/json"),
                ("Content-Length", "2"),
                ("Content-Length", "2"),
            ],
            body=b"{}",
        )
        assert dup_len == 400
        assert dup_len_body == b""
        dup_te, _, dup_te_body = _post_header_list(
            service.port,
            [
                ("Host", host),
                ("Content-Type", "application/json"),
                ("Transfer-Encoding", "identity"),
                ("Transfer-Encoding", "chunked"),
                ("Content-Length", "2"),
            ],
            body=b"{}",
        )
        assert dup_te == 400
        assert dup_te_body == b""


def test_non_ascii_content_length_is_bad_request_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        request = (
            f"POST /mcp HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{service.port}\r\n"
            f"Content-Type: application/json\r\n"
            "Content-Length: \u00b2\r\n"
            f"\r\n"
        ).encode("latin-1")
        status, headers, body, leftover = raw_exchange(service.port, request)
        assert status == 400
        assert headers.get("Connection") == "close"
        assert body == b""
        assert leftover == b""
        captured = capsys.readouterr()
        assert "Traceback" not in captured.err
        assert "ValueError" not in captured.err


def test_invalid_utf8_and_json_are_parse_errors(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        utf_status, _, utf_raw = http_request(
            service.port,
            method="POST",
            body=b"\xff\xfe",
            headers={"Content-Type": "application/json"},
        )
        assert utf_status == 200
        utf_body = object_dict(json.loads(utf_raw.decode("utf-8")))
        utf_error = object_dict(utf_body["error"])
        assert utf_error["code"] == PARSE_ERROR
        bad_status, _, bad_raw = http_request(
            service.port,
            method="POST",
            body=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        assert bad_status == 200
        bad_body = object_dict(json.loads(bad_raw.decode("utf-8")))
        bad_error = object_dict(bad_body["error"])
        assert bad_error["code"] == PARSE_ERROR


def test_expect_100_continue_bad_origin_closes(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        body = json.dumps(initialize_request()).encode("utf-8")
        request = (
            f"POST /mcp HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{service.port}\r\n"
            f"Origin: https://evil.example\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Expect: 100-continue\r\n"
            f"\r\n"
        ).encode("ascii")
        status, headers, raw, leftover = raw_exchange(service.port, request)
        assert status == 403
        assert headers.get("Connection") == "close"
        assert raw == b""
        assert leftover == b""


def test_shutdown_before_serve_does_not_deadlock(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    service = McpHttpService(mcp, host="127.0.0.1", port=0)
    service.shutdown()
    service.serve_forever()


def wait_connection_slots(
    service: McpHttpService, *, available: int, timeout: float = 2.0
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if service.available_connections == available:
            return
        time.sleep(0.01)
    remaining = service.available_connections
    raise AssertionError(f"expected {available} free connection slots, got {remaining}")


def assert_connection_slots_full(service: McpHttpService) -> None:
    assert service.available_connections == service.max_connections


def test_duplicate_content_type_is_rejected(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        host = f"127.0.0.1:{service.port}"
        status, headers, body = _post_header_list(
            service.port,
            [
                ("Host", host),
                ("Content-Type", "application/json"),
                ("Content-Type", "text/plain"),
            ],
            body=json.dumps(initialize_request()).encode("utf-8"),
        )
        assert status == 400
        assert headers.get("Connection") == "close"
        assert body == b""


def _recv_until_close(port: int, request: bytes) -> bytes:
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    try:
        sock.sendall(request)
        sock.shutdown(socket.SHUT_WR)
        chunks = bytearray()
        while True:
            try:
                chunk = sock.recv(4096)
            except TimeoutError:
                break
            if not chunk:
                break
            chunks.extend(chunk)
        return bytes(chunks)
    finally:
        sock.close()


def test_invalid_http_version_and_malformed_request_line_return_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0) as service:
        version = (
            f"POST /mcp HTTP/9.9\r\nHost: 127.0.0.1:{service.port}\r\n\r\n"
        ).encode("ascii")
        version_raw = _recv_until_close(service.port, version)
        assert version_raw.startswith(b"HTTP/1.1 ")
        version_status, version_headers, version_body, version_left = raw_exchange(
            service.port, version
        )
        assert version_status in {400, 505}
        assert version_headers.get("Connection") == "close"
        assert version_body == b""
        assert version_left == b""
        malformed = (
            f"THIS IS NOT A REQUEST LINE\r\nHost: 127.0.0.1:{service.port}\r\n\r\n"
        ).encode("ascii")
        malformed_raw = _recv_until_close(service.port, malformed)
        assert malformed_raw.startswith(b"HTTP/1.1 ")
        bad_status, bad_headers, bad_body, bad_leftover = raw_exchange(
            service.port, malformed
        )
        assert bad_status in {400, 505}
        assert bad_headers.get("Connection") == "close"
        assert bad_body == b""
        assert bad_leftover == b""
        captured = capsys.readouterr()
        assert "Traceback" not in captured.err


def test_connection_limit_returns_503_then_recovers(tmp_path: Path) -> None:
    mcp = _server(tmp_path)
    holders: list[socket.socket] = []
    with McpHttpService(mcp, host="127.0.0.1", port=0, max_connections=2) as service:
        try:
            for _ in range(2):
                sock = socket.create_connection(("127.0.0.1", service.port), timeout=5)
                sock.sendall(b"POST /mcp HTTP/1.1\r\n")
                holders.append(sock)
            wait_connection_slots(service, available=0)
            status, headers, raw = http_request(
                service.port,
                method="POST",
                body=json.dumps(initialize_request()).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            assert status == 503
            assert headers.get("Connection") == "close"
            assert raw == b""
        finally:
            for sock in holders:
                sock.close()
        wait_connection_slots(service, available=2)
        ok, _, payload = post_json(
            service.port,
            initialize_request(),
            extra_headers={"Connection": "close"},
        )
        assert ok == 200
        assert payload is not None
        wait_connection_slots(service, available=2)
        assert_connection_slots_full(service)


def test_connection_slot_released_when_thread_start_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mcp = _server(tmp_path)
    with McpHttpService(mcp, host="127.0.0.1", port=0, max_connections=2) as service:

        def fail_start(self: threading.Thread) -> None:
            raise RuntimeError("thread start failed")

        monkeypatch.setattr(threading.Thread, "start", fail_start)
        sock = socket.create_connection(("127.0.0.1", service.port), timeout=5)
        try:
            sock.sendall(
                (
                    f"POST /mcp HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{service.port}\r\n"
                    f"Content-Type: application/json\r\n"
                    f"Content-Length: 2\r\n"
                    f"\r\n"
                    "{}"
                ).encode("ascii")
            )
            sock.settimeout(1.0)
            with contextlib.suppress(TimeoutError, OSError):
                sock.recv(64)
        finally:
            sock.close()
        wait_connection_slots(service, available=2)
        monkeypatch.undo()
        assert_connection_slots_full(service)
        status, _, body = post_json(
            service.port,
            initialize_request(),
            extra_headers={"Connection": "close"},
        )
        assert status == 200
        assert body is not None
        wait_connection_slots(service, available=2)
        assert_connection_slots_full(service)


def test_concurrent_shutdown_versus_serve_forever_does_not_hang(
    tmp_path: Path,
) -> None:
    mcp = _server(tmp_path)
    for _ in range(40):
        service = McpHttpService(mcp, host="127.0.0.1", port=0)
        worker = threading.Thread(target=service.serve_forever, daemon=True)
        worker.start()
        service.shutdown()
        worker.join(timeout=5.0)
        assert not worker.is_alive()


@pytest.mark.skipif(
    not _ipv6_loopback_available(), reason="IPv6 loopback is unavailable"
)
def test_ipv6_loopback_round_trip(tmp_path: Path) -> None:
    mcp = _server(tmp_path, max_budget=2)
    with McpHttpService(mcp, host="::1", port=0) as service:
        status, headers, init = post_json(
            service.port, initialize_request(), host="::1"
        )
        assert status == 200
        assert init is not None
        assert "mcp-session-id" not in {key.lower() for key in headers}
        listed_status, _, listed = post_json(
            service.port,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            host="::1",
        )
        assert listed_status == 200
        assert listed is not None
        tools = object_list(object_dict(listed["result"])["tools"])
        names = {str(object_dict(tool)["name"]) for tool in tools}
        assert names == {"budget_status", "adaptive_query", "gate_summary"}
