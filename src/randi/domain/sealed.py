"""Sealed vault case contract. Trusted process only; never reported."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from randi.domain.digests import canonical_json_bytes, sha256_json
from randi.domain.errors import ContractError
from randi.domain.models import DomainModel, Split

type JSONScalar = str | int | float | bool | None
type JSONValue = JSONScalar | list[JSONValue] | dict[str, JSONValue]


class SealedCase(DomainModel):
    """Holdout/visible/canary payload used only inside the trusted orchestrator."""

    case_id: str = Field(min_length=1)
    split: Split
    is_protected: bool = False
    input: JSONValue
    expected: JSONValue

    @model_validator(mode="after")
    def json_serializable(self) -> Self:
        try:
            canonical_json_bytes(self.input)
            canonical_json_bytes(self.expected)
        except ContractError as exc:
            raise ValueError("input and expected must be JSON-serializable") from exc
        return self

    def digest(self) -> str:
        return sha256_json(self.model_dump(mode="json"))

    def input_hash(self) -> str:
        return sha256_json(self.input)

    def stdin_bytes(self) -> bytes:
        return canonical_json_bytes(self.input)
