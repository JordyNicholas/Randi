"""Line-delimited JSON-RPC 2.0 client for `randi mcp` (stdio, shell=False)."""

from __future__ import annotations

import json
import math
import os
import select
import subprocess
import time
from collections.abc import Mapping
from typing import cast

DEFAULT_READ_TIMEOUT_SECONDS = 5.0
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
    ) -> None:
        if proc.stdin is None or proc.stdout is None:
            raise McpClientError("mcp pipes missing")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise McpClientError("invalid timeout")
        self._proc = proc
        self._stdin = proc.stdin
        self._stdout = proc.stdout
        self._timeout_seconds = timeout_seconds
        self._buf = bytearray()
        self._next_id = 1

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

    def close(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        self._proc.wait(timeout=5)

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
        except json.JSONDecodeError as exc:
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
        self._stdin.write((json.dumps(message, ensure_ascii=True) + "\n").encode())
        self._stdin.flush()
        line = self._read_line()
        try:
            parsed: object = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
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
        self._stdin.write((json.dumps(message, ensure_ascii=True) + "\n").encode())
        self._stdin.flush()

    def _read_line(self) -> bytes:
        """Read one newline-delimited frame with a bounded wait.

        Uses ``select`` + ``os.read`` so a hung server cannot block forever, and
        so ``readline`` is never mixed with readiness checks.
        """
        deadline = time.monotonic() + self._timeout_seconds
        fd = self._stdout.fileno()
        while True:
            newline_at = self._buf.find(b"\n")
            if newline_at != -1:
                line = bytes(self._buf[:newline_at])
                del self._buf[: newline_at + 1]
                if line.endswith(b"\r"):
                    line = line[:-1]
                return line
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise McpClientError("mcp read timeout")
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise McpClientError("mcp read timeout")
            chunk = os.read(fd, _READ_CHUNK)
            if chunk == b"":
                raise McpClientError("mcp closed stdout")
            self._buf.extend(chunk)
