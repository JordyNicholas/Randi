"""Canonical SHA-256 digests for immutable cache keys (ADR 0007)."""

from __future__ import annotations

import hashlib
import json

from randi.domain.errors import ContractError

DIGEST_HEX_LEN = 64


def canonical_json_bytes(value: object) -> bytes:
    """Serialize a JSON value with sorted keys. Does not echo the value on error."""
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ContractError("value is not canonical JSON") from exc


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(value: object) -> str:
    return sha256_hex(canonical_json_bytes(value))


def require_digest(value: str, *, what: str = "digest") -> str:
    hex_digits = "0123456789abcdef"
    if len(value) != DIGEST_HEX_LEN or any(ch not in hex_digits for ch in value):
        raise ContractError(f"invalid {what}")
    return value
