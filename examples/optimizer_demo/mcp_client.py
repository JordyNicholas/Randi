"""Line-delimited JSON-RPC 2.0 client for `randi mcp` (stdio, shell=False)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from typing import cast


class McpClientError(RuntimeError):
    """Content-free client failure (no holdout text, no paths)."""


class StdioMcpClient:
    """Talk to a running ``randi mcp`` child. Never starts the server itself."""

    def __init__(self, proc: subprocess.Popen[bytes]) -> None:
        if proc.stdin is None or proc.stdout is None:
            raise McpClientError("mcp pipes missing")
        self._proc = proc
        self._stdin = proc.stdin
        self._stdout = proc.stdout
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
        payload: object = json.loads(text)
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
        line = self._stdout.readline()
        if line == b"":
            raise McpClientError("mcp closed stdout")
        parsed: object = json.loads(line.decode("utf-8"))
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
