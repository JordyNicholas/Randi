"""Shared DeepEval case_id anti-gaming checks (ADR 0003)."""

from __future__ import annotations

import re
from typing import cast

from randi.domain.errors import ContractError

POSITIONAL_CASE_ID = re.compile(
    r"^(?:conversational_)?test_case_\d+$",
    re.IGNORECASE,
)


def is_positional_case_id(value: str) -> bool:
    return POSITIONAL_CASE_ID.fullmatch(value.strip()) is not None


def require_stable_case_id(value: str, *, what: str = "case_id") -> str:
    stripped = value.strip()
    if not stripped:
        raise ContractError(f"{what} is required")
    if is_positional_case_id(stripped):
        raise ContractError(f"positional {what} is not allowed")
    return stripped


def reject_positional_expected(expected: object) -> None:
    """Fail closed if expected metadata uses a positional DeepEval id."""
    if not isinstance(expected, dict):
        return
    payload = cast(dict[str, object], expected)
    for key in ("case_id", "caseId", "name"):
        value = payload.get(key)
        if isinstance(value, str) and is_positional_case_id(value):
            raise ContractError("positional case_id is not allowed")
