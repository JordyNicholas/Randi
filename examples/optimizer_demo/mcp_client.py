"""Line-delimited JSON-RPC 2.0 client for `randi mcp` (stdio, shell=False).

Readiness waits use ``select.select`` on the child's stdout pipe. That is
POSIX-only: Windows ``select`` accepts sockets, not anonymous pipes. This
demo client targets Unix (Linux / macOS).
"""

from __future__ import annotations

import json
import math
import os
import select
import subprocess
import time
from collections.abc import Mapping
from typing import Self, cast

DEFAULT_READ_TIMEOUT_SECONDS = 5.0
# Receive cap for one JSON-RPC line. Independent of the server stdin cap
# (`MAX_JSONRPC_LINE_BYTES` = 65536) so `_buf` cannot grow without bound.
MAX_MCP_FRAME_BYTES = 1024 * 1024
_READ_CHUNK = 4096


class McpClientError(RuntimeError):
    """Content-free client failure (no holdout text, no paths)."""


class StdioMcpClient:
    """Talk to a running ``randi mcp`` child. Never starts the server itself."""

    def __init__(
        self,
        proc: subprocess.Popen[bytes],
        *,
        timeout_seconds: float = DEFAULT_READ_TIMEOUT_SECONDS,
        max_line_bytes: int = MAX_MCP_FRAME_BYTES,
    ) -> None:
        if proc.stdin is None or proc.stdout is None:
            raise McpClientError("mcp pipes missing")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise McpClientError("invalid timeout")
        if max_line_bytes <= 0:
            raise McpClientError("invalid max frame size")
        self._proc = proc
        self._stdin = proc.stdin
        self._stdout = proc.stdout
        self._timeout_seconds = timeout_seconds
        self._max_line_bytes = max_line_bytes
        self._buf = bytearray()
        self._next_id = 1

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def initialize(self) -> dict[str, object]:
        result = self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "randi-optimizer-demo", "version": "0"},
            },
        )
        self._notify("notifications/initialized")
        return result

    def budget_status(self) -> dict[str, object]:
        return self._tool("budget_status", {})

    def adaptive_query(self, visible_score: float) -> dict[str, object]:
        return self._tool("adaptive_query", {"visible_score": visible_score})

    def gate_summary(self) -> dict[str, object]:
        return self._tool("gate_summary", {})

    def close(self) -> None:
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            if self._proc.stdout is not None:
                self._proc.stdout.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            self._proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            self._proc.kill()
        except OSError:
            return
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired as exc:
            raise McpClientError("mcp process did not exit") from exc
        except OSError:
            return

    def _tool(self, name: str, arguments: Mapping[str, object]) -> dict[str, object]:
        result = self._request(
            "tools/call",
            {"name": name, "arguments": dict(arguments)},
        )
        content = result.get("content")
        if not isinstance(content, list) or not content:
            raise McpClientError("invalid tool result")
        items = cast(list[object], content)
        item = items[0]
        if not isinstance(item, dict):
            raise McpClientError("invalid tool result")
        typed_item = cast(dict[str, object], item)
        text = typed_item.get("text")
        if not isinstance(text, str):
            raise McpClientError("invalid tool result")
        if result.get("isError") is True:
            return {"isError": True, "message": text}
        try:
            payload: object = json.loads(text)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise McpClientError("invalid tool result") from exc
        if not isinstance(payload, dict):
            raise McpClientError("invalid tool result")
        out = cast(dict[str, object], payload)
        out["isError"] = False
        return out

    def _request(
        self, method: str, params: Mapping[str, object] | None = None
    ) -> dict[str, object]:
        rpc_id = self._next_id
        self._next_id += 1
        message: dict[str, object] = {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "method": method,
        }
        if params is not None:
            message["params"] = dict(params)
        self._write_stdin(message)
        line = self._read_line()
        try:
            parsed: object = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            raise McpClientError("invalid json-rpc") from exc
        if not isinstance(parsed, dict):
            raise McpClientError("invalid json-rpc")
        body = cast(dict[str, object], parsed)
        if "error" in body:
            raise McpClientError("json-rpc error")
        result = body.get("result")
        if not isinstance(result, dict):
            raise McpClientError("invalid json-rpc result")
        return cast(dict[str, object], result)

    def _notify(self, method: str) -> None:
        message = {"jsonrpc": "2.0", "method": method}
        self._write_stdin(message)

    def _write_stdin(self, message: Mapping[str, object]) -> None:
        payload = (json.dumps(dict(message), ensure_ascii=True) + "\n").encode()
        try:
            self._stdin.write(payload)
            self._stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise McpClientError("mcp stdin closed") from exc

    def _read_line(self) -> bytes:
        """Read one newline-delimited frame with a bounded wait and size cap.

        Uses ``select.select`` + ``os.read`` so a hung server cannot block
        forever, and so ``readline`` is never mixed with readiness checks.

        ``select.select`` on anonymous pipes is POSIX-only. Windows ``select``
        supports sockets, not pipe file descriptors; this client is Unix-only.
        """
        deadline = time.monotonic() + self._timeout_seconds
        try:
            fd = self._stdout.fileno()
        except (OSError, ValueError) as exc:
            raise McpClientError("mcp read failed") from exc
        search_from = 0
        while True:
            newline_at = self._buf.find(b"\n", search_from)
            if newline_at != -1:
                if newline_at > self._max_line_bytes:
                    self._buf.clear()
                    raise McpClientError("mcp frame too large")
                line = bytes(self._buf[:newline_at])
                del self._buf[: newline_at + 1]
                if line.endswith(b"\r"):
                    line = line[:-1]
                return line
            if len(self._buf) > self._max_line_bytes:
                self._buf.clear()
                raise McpClientError("mcp frame too large")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise McpClientError("mcp read timeout")
            try:
                # POSIX pipes only; Windows select() does not accept pipe fds.
                ready, _, _ = select.select([fd], [], [], remaining)
            except (OSError, ValueError) as exc:
                raise McpClientError("mcp read failed") from exc
            if not ready:
                raise McpClientError("mcp read timeout")
            try:
                chunk = os.read(fd, _READ_CHUNK)
            except (OSError, ValueError) as exc:
                raise McpClientError("mcp read failed") from exc
            if chunk == b"":
                raise McpClientError("mcp closed stdout")
            search_from = len(self._buf)
            self._buf.extend(chunk)
