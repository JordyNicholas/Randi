"""OpenAI Evals JSONL importer. No `evals` dependency (ADR 0014)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from randi.adapters.artifact_import import (
    assert_unique_case_ids,
    extract_slices,
    first_case_id,
    load_artifact_text,
    mapped_case,
    mapped_metric,
    optional_nonneg_float,
    optional_nonneg_int,
    parse_jsonl_objects,
    require_explicit_case_id,
)
from randi.domain.errors import ContractError
from randi.domain.models import CaseResult, MetricResult, Split, Variant

_SKIP_TYPES = frozenset({"spec", "final_report", "sampling"})


def _empty_metrics() -> list[MetricResult]:
    return []


@dataclass
class _Accumulator:
    case_id: str
    passed: bool | None = None
    saw_match: bool = False
    saw_metrics: bool = False
    saw_result: bool = False
    latency_ms: float | None = None
    cost_usd: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    slices: tuple[str, ...] = ()
    metrics: list[MetricResult] = field(default_factory=_empty_metrics)


class OpenAIEvalsImportAdapter:
    """Read an OpenAI Evals JSONL run log into `CaseResult` rows."""

    def __init__(
        self,
        path: Path,
        *,
        variant: Variant,
        split: Split = "visible",
        slice_field: str | None = None,
    ) -> None:
        self._path = path
        self._variant: Variant = variant
        self._split: Split = split
        self._slice_field = slice_field

    def load(self) -> tuple[CaseResult, ...]:
        text = load_artifact_text(self._path, what="OpenAI Evals import")
        events = parse_jsonl_objects(text, what="OpenAI Evals import")
        by_id: dict[str, _Accumulator] = {}
        for event in events:
            if _skip(event):
                continue
            case_id = require_explicit_case_id(
                event.get("sample_id"),
                event.get("case_id"),
                _data(event).get("sample_id"),
                _data(event).get("case_id"),
                what="sample_id",
            )
            acc = by_id.get(case_id)
            if acc is None:
                acc = _Accumulator(case_id=case_id)
                by_id[case_id] = acc
            _merge(acc, event, slice_field=self._slice_field)
        rows = tuple(
            mapped_case(
                case_id=acc.case_id,
                split=self._split,
                variant=self._variant,
                passed=acc.passed,
                slices=acc.slices,
                latency_ms=acc.latency_ms,
                cost_usd=acc.cost_usd,
                tokens_in=acc.tokens_in,
                tokens_out=acc.tokens_out,
                metrics=tuple(acc.metrics),
                what="OpenAI Evals import",
            )
            for acc in by_id.values()
            if acc.saw_result
        )
        if not rows:
            raise ContractError("OpenAI Evals import contained no results")
        assert_unique_case_ids(rows, what="OpenAI Evals import")
        return rows


def _skip(event: dict[str, object]) -> bool:
    typ = event.get("type")
    if typ in _SKIP_TYPES:
        return True
    has_id = first_case_id(event.get("sample_id"), event.get("case_id")) is not None
    if "final_report" in event and not has_id:
        return True
    return bool("spec" in event and typ is None and not has_id)


def _data(event: dict[str, object]) -> dict[str, object]:
    blob = event.get("data")
    if isinstance(blob, dict):
        return cast(dict[str, object], blob)
    return {}


def _merge(
    acc: _Accumulator, event: dict[str, object], *, slice_field: str | None
) -> None:
    typ = event.get("type")
    data = _data(event)
    slices = extract_slices(event, slice_field)
    if slices:
        if acc.slices and acc.slices != slices:
            raise ContractError("OpenAI Evals import has conflicting slices")
        acc.slices = slices
    pass_event = typ == "match" or _has_pass_signal(event, data)
    metrics_event = typ == "metrics" or _has_metric_fields(event, data)
    if pass_event:
        if acc.saw_match:
            raise ContractError("OpenAI Evals import contains duplicate case_id values")
        acc.saw_match = True
        acc.saw_result = True
        acc.passed = _passed(event, data)
    if metrics_event:
        if acc.saw_metrics:
            raise ContractError("OpenAI Evals import contains duplicate metrics")
        acc.saw_metrics = True
        acc.saw_result = True
        _apply_metrics(acc, event, data)
        if acc.passed is None:
            acc.passed = _passed_from_score(event, data)


def _has_pass_signal(event: dict[str, object], data: dict[str, object]) -> bool:
    for blob in (event, data):
        for key in ("correct", "passed", "match", "success"):
            if isinstance(blob.get(key), bool):
                return True
    return False


def _has_metric_fields(event: dict[str, object], data: dict[str, object]) -> bool:
    keys = (
        "latency_ms",
        "cost_usd",
        "tokens_in",
        "tokens_out",
        "accuracy",
        "score",
    )
    return any(key in event or key in data for key in keys)


def _passed(event: dict[str, object], data: dict[str, object]) -> bool | None:
    for blob in (data, event):
        for key in ("correct", "passed", "match", "success"):
            value = blob.get(key)
            if isinstance(value, bool):
                return value
    return _passed_from_score(event, data)


def _passed_from_score(
    event: dict[str, object], data: dict[str, object]
) -> bool | None:
    for blob in (data, event):
        for key in ("accuracy", "score"):
            value = blob.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            number = optional_nonneg_float(value, what="score")
            if number is None:
                continue
            return number >= 0.5
    return None


def _apply_metrics(
    acc: _Accumulator, event: dict[str, object], data: dict[str, object]
) -> None:
    for blob in (data, event):
        if acc.latency_ms is None:
            acc.latency_ms = optional_nonneg_float(
                blob.get("latency_ms"), what="latency_ms"
            )
        if acc.cost_usd is None:
            acc.cost_usd = optional_nonneg_float(blob.get("cost_usd"), what="cost_usd")
        if acc.tokens_in is None:
            acc.tokens_in = optional_nonneg_int(blob.get("tokens_in"), what="tokens_in")
        if acc.tokens_out is None:
            acc.tokens_out = optional_nonneg_int(
                blob.get("tokens_out"), what="tokens_out"
            )
        for key in ("accuracy", "score"):
            value = blob.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            number = optional_nonneg_float(value, what=key)
            if number is None:
                continue
            acc.metrics.append(
                mapped_metric(name=key, score=number, what="OpenAI Evals import")
            )
            break
