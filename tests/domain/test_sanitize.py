"""Zero-leak projection of MCP aggregates (FR-21, NFR-08, SEC-02)."""

from __future__ import annotations

import pytest

from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.sanitize import (
    FORBIDDEN_RESPONSE_KEYS,
    public_error_message,
    sanitize_public_mapping,
)


def test_sanitize_allows_aggregate_keys_only() -> None:
    payload = {
        "released_score": 0.7,
        "kind": "visible",
        "budget_remaining": 2,
        "budget_consumed_this_query": 0,
        "mechanism": "thresholdout",
        "improved": None,
    }
    assert sanitize_public_mapping(payload) == payload


def test_sanitize_rejects_holdout_case_ids_and_text_keys() -> None:
    for key in (
        "case_id",
        "case_ids",
        "output",
        "actual_output",
        "expected",
        "prompt",
        "holdout_score",
        "vault",
        "per_case",
    ):
        with pytest.raises(ContractError, match="aggregate"):
            sanitize_public_mapping({key: "secret", "released_score": 0.1})


def test_sanitize_rejects_nested_forbidden_keys() -> None:
    with pytest.raises(ContractError, match="aggregate"):
        sanitize_public_mapping(
            {
                "released_score": 0.1,
                "extra": {"case_id": "h-0"},
            }
        )


def test_sanitize_rejects_holdout_phrase_in_string_values() -> None:
    with pytest.raises(ContractError, match="aggregate"):
        sanitize_public_mapping(
            {
                "released_score": 0.1,
                "kind": "UNIQUE_HOLDOUT_PHRASE leaked",
            }
        )


def test_forbidden_key_set_covers_holdout_surface() -> None:
    expected = {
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
    assert expected <= {k.lower() for k in FORBIDDEN_RESPONSE_KEYS}


def test_public_error_message_is_content_free() -> None:
    assert public_error_message(
        QueryBudgetExceeded("holdout query budget exceeded")
    ) == ("budget exhausted")
    assert (
        public_error_message(ContractError("cannot read /secret/vault.jsonl: boom"))
        == "invalid request"
    )
    assert (
        public_error_message(RuntimeError("UNIQUE_HOLDOUT in /vault"))
        == "internal error"
    )
