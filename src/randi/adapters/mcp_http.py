"""Loopback MCP Streamable HTTP transport (ADR 0015, SEP-3609).

Stdlib ``ThreadingHTTPServer`` only. Binds ``127.0.0.1`` / ``::1``. Aggregates
only: the JSON-RPC core is ``McpStdioServer.handle_payload``.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import sys
import threading
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast
from urllib.parse import urlsplit

from randi.adapters.artifact_import import parse_json_value
from randi.adapters.mcp_stdio import PARSE_ERROR, McpStdioServer
from randi.domain.errors import ContractError

MCP_HTTP_PATH = "/mcp"
MCP_HTTP_SOCKET_TIMEOUT = 10.0
MAX_MCP_HTTP_BODY_BYTES = 1_048_576
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1"})


def validate_bind_host(host: str) -> str:
    """Accept only the literal loopback addresses ``127.0.0.1`` and ``::1``."""
    if host not in LOOPBACK_HOSTS:
        raise ContractError("host must be loopback")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ContractError("host must be loopback") from exc
    if addr.is_unspecified or not addr.is_loopback:
        raise ContractError("host must be loopback")
    return host


def validate_port(port: int) -> int:
    if isinstance(port, bool):
        raise ContractError("invalid port")
    if port < 0 or port > 65535:
        raise ContractError("invalid port")
    return port


def validate_allowed_origin(value: str) -> str:
    if not value or any(ch.isspace() for ch in value):
        raise ContractError("invalid allowed origin")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"}:
        raise ContractError("invalid allowed origin")
    if parts.path or parts.query or parts.fragment:
        raise ContractError("invalid allowed origin")
    if not parts.netloc or parts.username is not None or parts.password is not None:
        raise ContractError("invalid allowed origin")
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin != value:
        raise ContractError("invalid allowed origin")
    return origin


def host_header_allowed(
    header: str | None, *, bound_host: str, bound_port: int
) -> bool:
    if header is None:
        return False
    got = header.strip()
    if not got:
        return False
    allowed: set[str] = set()
    if bound_host == "127.0.0.1":
        allowed.add(f"127.0.0.1:{bound_port}")
        if bound_port == 80:
            allowed.add("127.0.0.1")
    elif bound_host == "::1":
        allowed.add(f"[::1]:{bound_port}")
        if bound_port == 80:
            allowed.add("[::1]")
    return got.casefold() in {item.casefold() for item in allowed}


def content_type_is_json(value: str | None) -> bool:
    if value is None:
        return False
    chunks = [part.strip() for part in value.split(";")]
    if not chunks or chunks[0].lower() != "application/json":
        return False
    for param in chunks[1:]:
        if not param:
            continue
        if "=" not in param:
            return False
        key, raw = param.split("=", 1)
        if key.strip().lower() != "charset":
            return False
        charset = raw.strip().strip('"').lower()
        if charset != "utf-8":
            return False
    return True


class LoopbackMcpHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    timeout = MCP_HTTP_SOCKET_TIMEOUT

    mcp: McpStdioServer
    allowed_origins: frozenset[str]
    bound_host: str

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        mcp: McpStdioServer,
        allowed_origins: frozenset[str],
        bound_host: str,
    ) -> None:
        if bound_host == "::1":
            self.address_family = socket.AF_INET6
        self.mcp = mcp
        self.allowed_origins = allowed_origins
        self.bound_host = bound_host
        super().__init__(server_address, McpHttpHandler)

    def get_request(self) -> tuple[socket.socket, tuple[object, ...]]:
        request, client_address = super().get_request()
        request.settimeout(MCP_HTTP_SOCKET_TIMEOUT)
        return request, client_address

    @property
    def bound_port(self) -> int:
        return int(self.server_address[1])


class McpHttpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = MCP_HTTP_SOCKET_TIMEOUT
    disable_nagle_algorithm = True

    @property
    def _httpd(self) -> LoopbackMcpHttpServer:
        return cast(LoopbackMcpHttpServer, self.server)

    def version_string(self) -> str:
        return "randi"

    def log_message(self, format: str, *args: object) -> None:
        del format, args
        return

    def log_request(self, code: object = "-", size: object = "-") -> None:
        del code, size
        return

    def log_error(self, format: str, *args: object) -> None:
        del format, args
        return

    def send_error(
        self, code: int, message: str | None = None, explain: str | None = None
    ) -> None:
        del message, explain
        mapped = int(code)
        if mapped == 501:
            mapped = 405
            self._send_empty(mapped, extra={"Allow": "POST"})
            return
        self._send_empty(mapped)

    def handle_expect_100(self) -> bool:
        if not host_header_allowed(
            self.headers.get("Host"),
            bound_host=self._httpd.bound_host,
            bound_port=self._httpd.bound_port,
        ):
            self._send_empty(403)
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self._httpd.allowed_origins:
            self._send_empty(403)
            return False
        self.send_response_only(100)
        self.end_headers()
        return True

    def handle_one_request(self) -> None:
        try:
            self.raw_requestline = self.rfile.readline(65537)
            if len(self.raw_requestline) > 65536:
                self.close_connection = True
                self._send_empty(400)
                return
            if not self.raw_requestline:
                self.close_connection = True
                return
            if not self.parse_request():
                return
            self._dispatch()
            self.wfile.flush()
        except TimeoutError:
            self.close_connection = True
            return
        except OSError:
            self.close_connection = True
            return

    def _dispatch(self) -> None:
        if not host_header_allowed(
            self.headers.get("Host"),
            bound_host=self._httpd.bound_host,
            bound_port=self._httpd.bound_port,
        ):
            self._send_empty(403)
            return
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self._httpd.allowed_origins:
            self._send_empty(403)
            return
        if self.path != MCP_HTTP_PATH:
            self._send_empty(404)
            return
        if self.command != "POST":
            self._send_empty(405, extra={"Allow": "POST"})
            return
        self._handle_post()

    def _handle_post(self) -> None:
        if not content_type_is_json(self.headers.get("Content-Type")):
            self._send_empty(415)
            return
        encoding = self.headers.get("Transfer-Encoding")
        if encoding is not None and encoding.strip().lower() not in {"", "identity"}:
            self._send_empty(411)
            return
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self._send_empty(411)
            return
        if not raw_length.isdigit():
            self._send_empty(400)
            return
        length = int(raw_length)
        if length > MAX_MCP_HTTP_BODY_BYTES:
            self._send_empty(413)
            return
        try:
            body = self.rfile.read(length)
        except (TimeoutError, OSError):
            self.close_connection = True
            return
        if len(body) != length:
            self._send_empty(400)
            return
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            self._send_json(_parse_error_body())
            return
        try:
            payload: object = parse_json_value(text, what="mcp")
        except ContractError:
            self._send_json(_parse_error_body())
            return
        reply = self._httpd.mcp.handle_payload(payload)
        if reply is None:
            self._send_empty(202)
            return
        self._send_json(reply)

    def _send_empty(self, code: int, extra: dict[str, str] | None = None) -> None:
        self.send_response_only(code)
        self.send_header("Date", self.date_time_string())
        self._security_headers()
        if extra is not None:
            for key, value in extra.items():
                self.send_header(key, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_json(self, payload: dict[str, object]) -> None:
        body = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode(
            "utf-8"
        )
        self.send_response_only(200)
        self.send_header("Date", self.date_time_string())
        self._security_headers()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")


class McpHttpService:
    """Bound loopback MCP HTTP server. Use ``start_background`` in tests."""

    def __init__(
        self,
        mcp: McpStdioServer,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        allowed_origins: Sequence[str] = (),
    ) -> None:
        bound_host = validate_bind_host(host)
        bound_port = validate_port(port)
        origins = frozenset(validate_allowed_origin(item) for item in allowed_origins)
        self._httpd = LoopbackMcpHttpServer(
            (bound_host, bound_port),
            mcp=mcp,
            allowed_origins=origins,
            bound_host=bound_host,
        )
        self.host = bound_host
        self.port = self._httpd.bound_port
        self._thread: threading.Thread | None = None

    def serve_forever(self) -> None:
        self._httpd.serve_forever()

    def start_background(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None

    def __enter__(self) -> McpHttpService:
        self.start_background()
        return self

    def __exit__(
        self,
        exc_type: object,
        exc: object,
        traceback: object,
    ) -> None:
        del exc_type, exc, traceback
        self.shutdown()


def serve_mcp_http(
    mcp: McpStdioServer,
    *,
    host: str,
    port: int,
    allowed_origins: Sequence[str],
) -> int:
    service = McpHttpService(mcp, host=host, port=port, allowed_origins=allowed_origins)
    try:
        print(f"listening {service.host} {service.port}", file=sys.stderr, flush=True)
        service.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        service.shutdown()
    return 0


def _parse_error_body() -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": PARSE_ERROR, "message": "Parse error"},
    }
