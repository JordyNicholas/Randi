"""Zero-leak projection of public MCP payloads (ADR 0003, ADR 0009).

The MCP adapter must only serialize mappings that pass ``sanitize_public_mapping``.
Forbidden keys and holdout-shaped strings are contract errors, never emitted.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import cast

from randi.domain.errors import ContractError, DomainError, QueryBudgetExceeded

type JSONScalar = str | int | float | bool | None
type JSONValue = JSONScalar | list[JSONValue] | dict[str, JSONValue]

FORBIDDEN_RESPONSE_KEYS: frozenset[str] = frozenset(
    {
        "case_id",
        "case_ids",
        "output",
        "actual_output",
        "actualoutput",
        "expected",
        "prompt",
        "input",
        "holdout_score",
        "holdout_text",
        "vault",
        "secret",
        "per_case",
        "pass_fail",
        "stdout",
        "stderr",
    }
)

_LEAK_MARKERS: tuple[str, ...] = (
    "UNIQUE_HOLDOUT",
    "UNIQUE_HOLDOUT_PHRASE",
    "holdout case",
    "vault path",
)


def public_error_message(exc: BaseException) -> str:
    """Map any exception to a content-free MCP / CLI-adjacent string."""
    if isinstance(exc, QueryBudgetExceeded):
        return "budget exhausted"
    if isinstance(exc, ContractError):
        return "invalid request"
    if isinstance(exc, DomainError):
        return "invalid request"
    return "internal error"


def sanitize_public_mapping(payload: Mapping[str, object]) -> dict[str, object]:
    """Return a JSON-ready copy or raise ``ContractError`` if a leak is present."""
    cleaned = _sanitize_mapping(payload, path="$")
    public: dict[str, object] = {}
    for key, value in cleaned.items():
        public[key] = value
    return public


def _sanitize_mapping(
    payload: Mapping[str, object], *, path: str
) -> dict[str, JSONValue]:
    out: dict[str, JSONValue] = {}
    for key, value in payload.items():
        lowered = key.lower()
        if lowered in FORBIDDEN_RESPONSE_KEYS or any(
            marker in lowered
            for marker in ("case_id", "holdout_score", "actual_output")
        ):
            raise ContractError("response is not aggregate-only")
        out[key] = _sanitize_value(value, path=f"{path}.{key}")
    return out


def _sanitize_value(value: object, *, path: str) -> JSONValue:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ContractError("response is not aggregate-only")
        return value
    if isinstance(value, str):
        _reject_leak_string(value)
        return value
    if isinstance(value, dict):
        as_dict = cast(dict[str, object], value)
        return _sanitize_mapping(as_dict, path=path)
    if isinstance(value, list):
        items = cast(list[object], value)
        return [_sanitize_value(item, path=f"{path}[]") for item in items]
    raise ContractError("response is not aggregate-only")


def _reject_leak_string(value: str) -> None:
    if len(value) > 4096:
        raise ContractError("response is not aggregate-only")
    lowered = value.lower()
    for marker in _LEAK_MARKERS:
        if marker.lower() in lowered:
            raise ContractError("response is not aggregate-only")
    if "case_id" in lowered:
        raise ContractError("response is not aggregate-only")
