"""JSONL `EvalResultSource` adapter."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from randi.domain.errors import ContractError
from randi.domain.models import CaseResult, Variant
from randi.domain.paths import read_text_limited


class JsonlSource:
    def __init__(self, path: Path, *, variant: Variant | None = None) -> None:
        self._path = path
        self._variant = variant

    def load(self) -> tuple[CaseResult, ...]:
        text = read_text_limited(self._path, what="eval results")

        rows: list[CaseResult] = []
        for line_no, raw in enumerate(text.splitlines(), start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                payload: object = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ContractError(
                    f"{self._path}:{line_no}: invalid JSON: {exc}"
                ) from exc
            except RecursionError as exc:
                raise ContractError(f"{self._path}:{line_no}: invalid JSON") from exc
            if not isinstance(payload, dict):
                raise ContractError(
                    f"{self._path}:{line_no}: JSONL row must be an object"
                )
            data = dict(cast(dict[str, object], payload))
            if self._variant is not None:
                existing = data.get("variant")
                if existing is not None and existing != self._variant:
                    raise ContractError(
                        f"{self._path}:{line_no}: variant {existing!r} does not match "
                        f"source variant {self._variant!r}"
                    )
                data["variant"] = self._variant
            try:
                rows.append(CaseResult.model_validate(data))
            except ValidationError as exc:
                raise ContractError(f"{self._path}:{line_no}: {exc}") from exc
        return tuple(rows)
