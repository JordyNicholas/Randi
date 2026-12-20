"""Shared MCP stdio test helpers. Names are synthetic; no holdout text."""

from __future__ import annotations

import json
from io import BytesIO
from typing import cast

from randi.adapters.mcp_stdio import McpStdioServer


def object_dict(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise AssertionError("expected a JSON object")
    return cast(dict[str, object], value)


def object_list(value: object) -> list[object]:
    if not isinstance(value, list):
        raise AssertionError("expected a JSON array")
    return cast(list[object], value)


def initialize_request() -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "tests", "version": "0"},
        },
    }


def exchange_mcp(
    server: McpStdioServer, requests: list[dict[str, object] | bytes]
) -> list[dict[str, object]]:
    stdin = BytesIO()
    for req in requests:
        if isinstance(req, bytes):
            stdin.write(req if req.endswith(b"\n") else req + b"\n")
        else:
            stdin.write((json.dumps(req, ensure_ascii=True) + "\n").encode("utf-8"))
    stdin.seek(0)
    stdout = BytesIO()
    server.serve(stdin, stdout)
    lines = stdout.getvalue().decode("utf-8").splitlines()
    return [object_dict(json.loads(line)) for line in lines]


def tool_payload(response: dict[str, object]) -> dict[str, object]:
    result = object_dict(response["result"])
    content = object_list(result["content"])
    item = object_dict(content[0])
    text = item["text"]
    if not isinstance(text, str):
        raise AssertionError("tool content text must be a string")
    return object_dict(json.loads(text))


def tool_call(
    rpc_id: int,
    name: str,
    arguments: dict[str, object] | None = None,
) -> dict[str, object]:
    params: dict[str, object] = {"name": name}
    if arguments is not None:
        params["arguments"] = arguments
    else:
        params["arguments"] = {}
    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "method": "tools/call",
        "params": params,
    }
