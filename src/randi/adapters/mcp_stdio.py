"""Stdio JSON-RPC 2.0 MCP server. Aggregates only (ADR 0009).

Operator-bound settings are injected at construction. Tool arguments never
include vault paths, runner commands, or budget DB paths.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import BinaryIO, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from randi.application.adaptive_query import submit_adaptive_query
from randi.domain.adaptive import (
    LadderParams,
    MechanismKind,
    ReleaseDecision,
    ThresholdoutParams,
    require_finite,
)
from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.noise import NoiseSource
from randi.domain.sanitize import public_error_message, sanitize_public_mapping
from randi.ports import BudgetLedger

JSONRPC = "2.0"
PROTOCOL_VERSION_DEFAULT = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2024-11-05", "2025-03-26", "2025-06-18"})
MAX_JSONRPC_LINE_BYTES = 65_536
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_SERVER_INSTRUCTIONS = (
    "Randi MCP returns aggregate scores and gate decisions only. "
    "Holdout case text, prompts, expected outputs, per-case scores, and "
    "case identifiers are never returned."
)


class _McpModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BudgetStatusArgs(_McpModel):
    pass


class GateSummaryArgs(_McpModel):
    pass


class AdaptiveQueryArgs(_McpModel):
    visible_score: float

    @field_validator("visible_score", mode="before")
    @classmethod
    def visible_is_strict_finite(cls, value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("visible_score must be a finite number")
        return require_finite(float(value), what="visible_score")


class InitializeParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    protocolVersion: str = Field(
        default=PROTOCOL_VERSION_DEFAULT, min_length=1, max_length=32
    )
    capabilities: dict[str, object] = Field(default_factory=dict[str, object])
    clientInfo: dict[str, object] | None = None


class ToolsCallParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    name: str = Field(min_length=1, max_length=64)
    arguments: dict[str, object] | None = None


_TOOL_BUDGET_STATUS: dict[str, object] = {
    "name": "budget_status",
    "description": (
        "Return remaining adaptive-holdout query budget and the active "
        "mechanism. Aggregates only."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
}

_TOOL_ADAPTIVE_QUERY: dict[str, object] = {
    "name": "adaptive_query",
    "description": (
        "Submit a visible/training aggregate score through the operator-bound "
        "Thresholdout or Ladder budget. Returns a released aggregate only."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "visible_score": {
                "type": "number",
                "description": "Visible/training aggregate score (finite number).",
            }
        },
        "required": ["visible_score"],
        "additionalProperties": False,
    },
}

_TOOL_GATE_SUMMARY: dict[str, object] = {
    "name": "gate_summary",
    "description": (
        "Return the last sanitized aggregate release and current budget. "
        "Never includes holdout text or per-case scores."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
}


class McpStdioServer:
    def __init__(
        self,
        *,
        ledger: BudgetLedger,
        holdout_score: float,
        mechanism: MechanismKind,
        thresholdout: ThresholdoutParams | None,
        ladder: LadderParams | None,
        noise: NoiseSource,
        server_name: str = "randi",
        server_version: str,
    ) -> None:
        self._ledger = ledger
        self._holdout_score = require_finite(holdout_score, what="holdout_score")
        self._mechanism = mechanism
        self._thresholdout = thresholdout
        self._ladder = ladder
        self._noise = noise
        self._server_name = server_name
        self._server_version = server_version
        self._initialized = False
        if mechanism is MechanismKind.THRESHOLDOUT and thresholdout is None:
            raise ContractError("invalid request")
        if mechanism is MechanismKind.LADDER and ladder is None:
            raise ContractError("invalid request")

    def serve(self, stdin: BinaryIO, stdout: BinaryIO) -> int:
        while True:
            try:
                raw = _read_line_limited(stdin, max_bytes=MAX_JSONRPC_LINE_BYTES)
            except _LineTooLong:
                _write_json(stdout, _error_obj(None, PARSE_ERROR, "Parse error"))
                continue
            if raw is None:
                return 0
            if raw == b"":
                continue
            self._handle_line(raw, stdout)
        return 0

    def _handle_line(self, raw: bytes, stdout: BinaryIO) -> None:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            _write_json(stdout, _error_obj(None, PARSE_ERROR, "Parse error"))
            return
        try:
            payload: object = json.loads(text)
        except json.JSONDecodeError:
            _write_json(stdout, _error_obj(None, PARSE_ERROR, "Parse error"))
            return
        except RecursionError:
            _write_json(stdout, _error_obj(None, PARSE_ERROR, "Parse error"))
            return
        except ValueError:
            _write_json(stdout, _error_obj(None, PARSE_ERROR, "Parse error"))
            return
        if isinstance(payload, list):
            _write_json(stdout, _error_obj(None, INVALID_REQUEST, "Invalid Request"))
            return
        if not isinstance(payload, dict):
            _write_json(stdout, _error_obj(None, INVALID_REQUEST, "Invalid Request"))
            return
        data = cast(dict[str, object], payload)
        if "id" in data:
            try:
                rpc_id = _jsonrpc_id(data["id"])
            except _InvalidJsonRpcId:
                _write_json(
                    stdout, _error_obj(None, INVALID_REQUEST, "Invalid Request")
                )
                return
            is_notification = False
        else:
            rpc_id = None
            is_notification = True
        try:
            result = self._dispatch(data, is_notification=is_notification)
        except _RpcError as exc:
            if is_notification:
                return
            _write_json(stdout, _error_obj(rpc_id, exc.code, exc.message))
            return
        except QueryBudgetExceeded as exc:
            if is_notification:
                return
            _write_json(
                stdout,
                _result_obj(rpc_id, _tool_error(public_error_message(exc))),
            )
            return
        except (ContractError, ValidationError, ValueError) as exc:
            if is_notification:
                return
            _write_json(
                stdout,
                _error_obj(
                    rpc_id,
                    INVALID_PARAMS,
                    public_error_message(exc),
                ),
            )
            return
        except Exception:
            if is_notification:
                return
            _write_json(
                stdout,
                _error_obj(rpc_id, INTERNAL_ERROR, "internal error"),
            )
            return
        if is_notification or result is _NO_REPLY:
            return
        _write_json(stdout, _result_obj(rpc_id, result))

    def _dispatch(self, data: dict[str, object], *, is_notification: bool) -> object:
        if data.get("jsonrpc") != JSONRPC:
            raise _RpcError(INVALID_REQUEST, "Invalid Request")
        method = data.get("method")
        if not isinstance(method, str) or not method or len(method) > 128:
            raise _RpcError(INVALID_REQUEST, "Invalid Request")
        params = data.get("params")
        if method == "initialize":
            return self._initialize(params)
        if method == "notifications/initialized":
            return _NO_REPLY
        if method == "ping":
            return {}
        if method in {"tools/list", "tools/call"} and not self._initialized:
            raise _RpcError(INVALID_REQUEST, "not initialized")
        if method == "tools/list":
            return {
                "tools": [_TOOL_BUDGET_STATUS, _TOOL_ADAPTIVE_QUERY, _TOOL_GATE_SUMMARY]
            }
        if method == "tools/call":
            return self._tools_call(params)
        if is_notification:
            return _NO_REPLY
        raise _RpcError(METHOD_NOT_FOUND, "Method not found")

    def _initialize(self, params: object) -> dict[str, object]:
        body: dict[str, object]
        if params is None:
            body = {}
        elif isinstance(params, dict):
            body = cast(dict[str, object], params)
        else:
            raise _RpcError(INVALID_PARAMS, "Invalid params")
        parsed = InitializeParams.model_validate(body)
        version = (
            parsed.protocolVersion
            if parsed.protocolVersion in SUPPORTED_PROTOCOL_VERSIONS
            else PROTOCOL_VERSION_DEFAULT
        )
        self._initialized = True
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {
                "name": self._server_name,
                "version": self._server_version,
            },
            "instructions": _SERVER_INSTRUCTIONS,
        }

    def _tools_call(self, params: object) -> dict[str, object]:
        if not isinstance(params, dict):
            raise _RpcError(INVALID_PARAMS, "Invalid params")
        call = ToolsCallParams.model_validate(cast(dict[str, object], params))
        arguments = call.arguments if call.arguments is not None else {}
        if call.name == "budget_status":
            BudgetStatusArgs.model_validate(arguments)
            return _tool_ok(self._budget_status_payload())
        if call.name == "adaptive_query":
            args = AdaptiveQueryArgs.model_validate(arguments)
            decision = submit_adaptive_query(
                ledger=self._ledger,
                visible_score=args.visible_score,
                holdout_score=self._holdout_score,
                thresholdout=self._thresholdout,
                ladder=self._ladder,
                noise=self._noise,
            )
            return _tool_ok(_release_payload(decision))
        if call.name == "gate_summary":
            GateSummaryArgs.model_validate(arguments)
            return _tool_ok(self._gate_summary_payload())
        raise _RpcError(INVALID_PARAMS, "unknown tool")

    def _budget_status_payload(self) -> dict[str, object]:
        snap = self._ledger.snapshot()
        payload: dict[str, object] = {
            "mechanism": snap.mechanism.value,
            "budget_remaining": snap.remaining,
            "budget_consumed": snap.consumed,
            "max_budget": snap.max_budget,
            "exhausted": snap.exhausted,
        }
        if snap.mechanism is MechanismKind.LADDER:
            payload["r_best"] = snap.r_best
        return sanitize_public_mapping(payload)

    def _gate_summary_payload(self) -> dict[str, object]:
        snap = self._ledger.snapshot()
        payload: dict[str, object] = {
            "mechanism": snap.mechanism.value,
            "budget_remaining": snap.remaining,
            "budget_consumed": snap.consumed,
            "max_budget": snap.max_budget,
            "exhausted": snap.exhausted,
            "last_kind": snap.last_kind.value if snap.last_kind is not None else None,
            "last_released_score": snap.last_released_score,
            "last_improved": snap.last_improved,
        }
        if snap.mechanism is MechanismKind.LADDER:
            payload["r_best"] = snap.r_best
        return sanitize_public_mapping(payload)


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class _LineTooLong(Exception):
    pass


class _InvalidJsonRpcId(Exception):
    pass


_NO_REPLY: object = object()
DRAIN_CHUNK = 4096

JsonRpcId = str | int | float | None


def _jsonrpc_id(value: object) -> JsonRpcId:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        raise _InvalidJsonRpcId
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    raise _InvalidJsonRpcId


def _result_obj(rpc_id: JsonRpcId, result: object) -> dict[str, object]:
    return {"jsonrpc": JSONRPC, "id": rpc_id, "result": result}


def _error_obj(rpc_id: JsonRpcId, code: int, message: str) -> dict[str, object]:
    return {
        "jsonrpc": JSONRPC,
        "id": rpc_id,
        "error": {"code": code, "message": message},
    }


def _release_payload(decision: ReleaseDecision) -> dict[str, object]:
    return sanitize_public_mapping(decision.public_payload())


def _tool_ok(payload: Mapping[str, object]) -> dict[str, object]:
    text = json.dumps(dict(payload), ensure_ascii=True, separators=(",", ":"))
    return {
        "content": [{"type": "text", "text": text}],
        "isError": False,
    }


def _tool_error(message: str) -> dict[str, object]:
    return {
        "content": [{"type": "text", "text": message}],
        "isError": True,
    }


def _write_json(stdout: BinaryIO, obj: dict[str, object]) -> None:
    line = json.dumps(obj, ensure_ascii=True, separators=(",", ":")) + "\n"
    stdout.write(line.encode("utf-8"))
    stdout.flush()


def _read_line_limited(stdin: BinaryIO, *, max_bytes: int) -> bytes | None:
    raw = stdin.readline(max_bytes + 1)
    if raw == b"":
        return None
    if b"\n" not in raw:
        if len(raw) > max_bytes:
            drain_overlong_line(stdin)
            raise _LineTooLong()
        return raw
    line = raw.split(b"\n", 1)[0]
    if line.endswith(b"\r"):
        line = line[:-1]
    if len(line) > max_bytes:
        raise _LineTooLong()
    return line


def drain_overlong_line(stdin: BinaryIO) -> None:
    """Discard the rest of the current line only.

    ``readline(limit)`` stops at ``\\n`` or ``limit``, so a later JSON-RPC
    request that shares a buffer with the overlong line is not swallowed.
    ``read(chunk)`` would consume past the newline.
    """
    while True:
        piece = stdin.readline(DRAIN_CHUNK)
        if piece == b"" or piece.endswith(b"\n"):
            return
