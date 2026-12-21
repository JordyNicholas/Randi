"""Ragas JSON / JSONL / CSV artifact importer. No `ragas` dependency (ADR 0014)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import cast

from randi.adapters.artifact_import import (
    as_object_dict,
    assert_unique_case_ids,
    extract_slices,
    load_artifact_text,
    mapped_case,
    mapped_metric,
    optional_nonneg_float,
    optional_nonneg_int,
    parse_csv_rows,
    parse_json_value,
    parse_jsonl_objects,
    require_explicit_case_id,
)
from randi.domain.errors import ContractError
from randi.domain.models import CaseResult, MetricResult, Split, Variant

RAGAS_METRICS = frozenset(
    {
        "faithfulness",
        "answer_relevancy",
        "answer_relevance",
        "context_precision",
        "context_recall",
        "context_utilization",
        "answer_correctness",
        "answer_similarity",
        "summarization_score",
        "aspect_critique",
        "noise_sensitivity",
        "hallucination",
    }
)
_OPERATIONAL = frozenset(
    {
        "case_id",
        "id",
        "passed",
        "latency_ms",
        "cost_usd",
        "tokens_in",
        "tokens_out",
        "lang",
        "split",
        "variant",
        "trial",
        "slice",
        "slices",
        "user_input",
        "response",
        "retrieved_contexts",
        "reference",
        "question",
        "answer",
        "contexts",
        "ground_truth",
    }
)


class RagasImportAdapter:
    """Read a Ragas JSON, JSONL, or CSV export into `CaseResult` rows."""

    def __init__(
        self,
        path: Path,
        *,
        variant: Variant,
        split: Split = "visible",
        slice_field: str | None = None,
        artifact_format: str | None = None,
        pass_threshold: float = 0.5,
    ) -> None:
        self._path = path
        self._variant: Variant = variant
        self._split: Split = split
        self._slice_field = slice_field
        self._format = artifact_format
        self._pass_threshold = pass_threshold

    def load(self) -> tuple[CaseResult, ...]:
        threshold = _require_threshold(self._pass_threshold)
        fmt = _infer_format(self._path, self._format)
        text = load_artifact_text(self._path, what="Ragas import")
        records = _records(text, fmt)
        if not records:
            raise ContractError("Ragas import contained no results")
        rows = tuple(
            _map_record(
                record,
                variant=self._variant,
                split=self._split,
                slice_field=self._slice_field,
                threshold=threshold,
            )
            for record in records
        )
        assert_unique_case_ids(rows, what="Ragas import")
        return rows


def _require_threshold(value: float) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        raise ContractError("pass-threshold must be a finite number in [0.0, 1.0]")
    return number


def _infer_format(path: Path, explicit: str | None) -> str:
    if explicit is not None:
        if explicit not in {"json", "jsonl", "csv"}:
            raise ContractError("Ragas import format must be json, jsonl, or csv")
        return explicit
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix == ".jsonl":
        return "jsonl"
    if suffix == ".json":
        return "json"
    raise ContractError("Ragas import format is required")


def _records(text: str, fmt: str) -> list[dict[str, object]]:
    if fmt == "csv":
        return [
            {key: value for key, value in row.items()}
            for row in parse_csv_rows(text, what="Ragas import")
        ]
    if fmt == "jsonl":
        return parse_jsonl_objects(text, what="Ragas import")
    payload = parse_json_value(text, what="Ragas import")
    if isinstance(payload, list):
        return [_as_record(item) for item in cast(list[object], payload)]
    raw = as_object_dict(payload, what="Ragas import")
    for key in ("scores", "dataset", "results"):
        nested = raw.get(key)
        if isinstance(nested, list):
            return [_as_record(item) for item in cast(list[object], nested)]
    return [_as_record(raw)]


def _as_record(payload: object) -> dict[str, object]:
    return as_object_dict(payload, what="Ragas result")


def _map_record(
    raw: dict[str, object],
    *,
    variant: Variant,
    split: Split,
    slice_field: str | None,
    threshold: float,
) -> CaseResult:
    case_id = require_explicit_case_id(raw.get("case_id"), raw.get("id"))
    metrics, scores = _metrics(raw, threshold=threshold, slice_field=slice_field)
    passed = _passed(raw, scores=scores, threshold=threshold)
    return mapped_case(
        case_id=case_id,
        split=split,
        variant=variant,
        passed=passed,
        slices=extract_slices(raw, slice_field),
        latency_ms=_optional_number(raw, "latency_ms"),
        cost_usd=_optional_number(raw, "cost_usd"),
        tokens_in=_optional_int(raw, "tokens_in"),
        tokens_out=_optional_int(raw, "tokens_out"),
        metrics=metrics,
        what="Ragas import",
    )


def _passed(
    raw: dict[str, object], *, scores: tuple[float, ...], threshold: float
) -> bool:
    if "passed" in raw and _present(raw.get("passed")):
        return _parse_bool(raw.get("passed"))
    if not scores:
        raise ContractError("Ragas result requires passed or metric columns")
    return all(score >= threshold for score in scores)


def _metrics(
    raw: dict[str, object], *, threshold: float, slice_field: str | None
) -> tuple[tuple[MetricResult, ...], tuple[float, ...]]:
    excluded = _OPERATIONAL
    if slice_field is not None:
        stripped_field = slice_field.strip()
        if stripped_field:
            excluded = _OPERATIONAL | {stripped_field}
    rows: list[MetricResult] = []
    scores: list[float] = []
    for key, value in raw.items():
        if key in excluded or not _present(value):
            continue
        if key not in RAGAS_METRICS and not _looks_numeric(value):
            continue
        if key not in RAGAS_METRICS and not key.isidentifier():
            continue
        number = _coerce_metric(value)
        if number is None:
            continue
        rows.append(
            mapped_metric(
                name=key,
                score=number,
                threshold=threshold,
                success=number >= threshold,
                what="Ragas import",
            )
        )
        scores.append(number)
    return tuple(rows), tuple(scores)


def _optional_number(raw: dict[str, object], key: str) -> float | None:
    if key not in raw or not _present(raw.get(key)):
        return None
    return optional_nonneg_float(_coerce_metric(raw.get(key)), what=key)


def _optional_int(raw: dict[str, object], key: str) -> int | None:
    if key not in raw or not _present(raw.get(key)):
        return None
    value = raw.get(key)
    if isinstance(value, str) and value.strip():
        stripped = value.strip()
        try:
            value = int(stripped)
        except ValueError:
            try:
                parsed = float(stripped)
            except ValueError as exc:
                raise ContractError(f"{key} must be an integer >= 0") from exc
            if not math.isfinite(parsed) or not parsed.is_integer():
                raise ContractError(f"{key} must be an integer >= 0") from None
            value = int(parsed)
    return optional_nonneg_int(value, what=key)


def _coerce_metric(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        try:
            parsed = float(value)
        except ValueError as exc:
            raise ContractError("Ragas metric is not numeric") from exc
        return optional_nonneg_float(parsed, what="metric")
    return optional_nonneg_float(value, what="metric")


def _looks_numeric(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, str) and value.strip():
        try:
            float(value)
        except ValueError:
            return False
        return True
    return False


def _present(value: object) -> bool:
    if value is None:
        return False
    return not (isinstance(value, str) and not value.strip())


def _parse_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value == 1:
            return True
        if value == 0:
            return False
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
    raise ContractError("passed must be a boolean")
