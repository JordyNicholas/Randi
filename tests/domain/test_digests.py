"""Canonical digest helpers."""

from __future__ import annotations

import pytest

from randi.domain.digests import require_digest, sha256_json
from randi.domain.errors import ContractError
from randi.domain.sealed import SealedCase


def test_sha256_json_is_key_order_insensitive() -> None:
    assert sha256_json({"b": 1, "a": 2}) == sha256_json({"a": 2, "b": 1})


def test_require_digest_rejects_injection() -> None:
    with pytest.raises(ContractError, match="invalid"):
        require_digest("a' OR '1'='1")
    with pytest.raises(ContractError, match="invalid"):
        require_digest("0" * 63)
    assert len(require_digest("a" * 64)) == 64


def test_sealed_case_digest_covers_payload() -> None:
    left = SealedCase(
        case_id="h-0",
        split="holdout",
        input={"n": 1},
        expected={"value": 1},
    )
    right = SealedCase(
        case_id="h-0",
        split="holdout",
        input={"n": 2},
        expected={"value": 1},
    )
    assert left.digest() != right.digest()
