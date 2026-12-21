"""Promptfoo JSON artifact importer. No `promptfoo` dependency (ADR 0014)."""

from __future__ import annotations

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
    parse_json_value,
    require_explicit_case_id,
)
from randi.domain.errors import ContractError
from randi.domain.models import CaseResult, MetricResult, Split, Variant


class PromptfooImportAdapter:
    """Read a Promptfoo JSON export into `CaseResult` rows."""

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
        text = load_artifact_text(self._path, what="Promptfoo import")
        payload = parse_json_value(text, what="Promptfoo import")
        items = _result_items(payload)
        if not items:
            raise ContractError("Promptfoo import contained no results")
        rows = tuple(
            _map_result(
                item,
                variant=self._variant,
                split=self._split,
                slice_field=self._slice_field,
            )
            for item in items
        )
        assert_unique_case_ids(rows, what="Promptfoo import")
        return rows


def _result_items(payload: object) -> list[object]:
    if isinstance(payload, list):
        return cast(list[object], payload)
    raw = as_object_dict(payload, what="Promptfoo import")
    results = raw.get("results")
    if isinstance(results, list):
        return cast(list[object], results)
    if isinstance(results, dict):
        inner = cast(dict[str, object], results)
        nested = inner.get("results")
        if isinstance(nested, list):
            return cast(list[object], nested)
        outputs = inner.get("outputs")
        if isinstance(outputs, list):
            return cast(list[object], outputs)
    outputs = raw.get("outputs")
    if isinstance(outputs, list):
        return cast(list[object], outputs)
    raise ContractError("Promptfoo import contained no results")


def _map_result(
    payload: object,
    *,
    variant: Variant,
    split: Split,
    slice_field: str | None,
) -> CaseResult:
    raw = as_object_dict(payload, what="Promptfoo result")
    test_case = raw.get("testCase", raw.get("test_case"))
    case_map: dict[str, object] = {}
    if isinstance(test_case, dict):
        case_map = cast(dict[str, object], test_case)
    meta_obj = case_map.get("metadata")
    vars_obj = case_map.get("vars")
    meta_d: dict[str, object] = (
        cast(dict[str, object], meta_obj) if isinstance(meta_obj, dict) else {}
    )
    vars_d: dict[str, object] = (
        cast(dict[str, object], vars_obj) if isinstance(vars_obj, dict) else {}
    )
    case_id = require_explicit_case_id(
        meta_d.get("case_id"),
        vars_d.get("case_id"),
        case_map.get("id"),
        raw.get("id"),
    )
    passed = _passed(raw)
    latency = optional_nonneg_float(
        raw.get("latencyMs", raw.get("latency_ms")), what="latency_ms"
    )
    cost = optional_nonneg_float(raw.get("cost", raw.get("cost_usd")), what="cost_usd")
    tokens_in, tokens_out = _token_usage(raw)
    metrics = _metrics(raw, passed=passed)
    return mapped_case(
        case_id=case_id,
        split=split,
        variant=variant,
        passed=passed,
        slices=extract_slices(raw, slice_field),
        latency_ms=latency,
        cost_usd=cost,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        metrics=metrics,
        what="Promptfoo import",
    )


def _passed(raw: dict[str, object]) -> bool | None:
    error = raw.get("error")
    if isinstance(error, str) and error.strip():
        return None
    success = raw.get("success")
    if isinstance(success, bool):
        return success
    passed = raw.get("pass")
    if isinstance(passed, bool):
        return passed
    score = raw.get("score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        number = float(score)
        if number != number or number in {float("inf"), float("-inf")}:
            raise ContractError("score must be a finite number")
        return number >= 0.5
    raise ContractError("Promptfoo result requires success, pass, or score")


def _token_usage(raw: dict[str, object]) -> tuple[int | None, int | None]:
    usage_obj: object = raw.get("tokenUsage", raw.get("token_usage"))
    if not isinstance(usage_obj, dict):
        response = raw.get("response")
        if isinstance(response, dict):
            response_map = cast(dict[str, object], response)
            nested = response_map.get("tokenUsage", response_map.get("token_usage"))
            usage_obj = nested
    if not isinstance(usage_obj, dict):
        return None, None
    blob = cast(dict[str, object], usage_obj)
    tokens_in = optional_nonneg_int(
        blob.get("prompt", blob.get("input")), what="tokens_in"
    )
    tokens_out = optional_nonneg_int(
        blob.get("completion", blob.get("output")), what="tokens_out"
    )
    return tokens_in, tokens_out


def _metrics(
    raw: dict[str, object], *, passed: bool | None
) -> tuple[MetricResult, ...]:
    rows: list[MetricResult] = []
    score = raw.get("score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        number = optional_nonneg_float(score, what="score")
        if number is not None:
            rows.append(
                mapped_metric(
                    name="score",
                    score=number,
                    success=passed,
                    threshold=None,
                    what="Promptfoo import",
                )
            )
    named = raw.get("namedScores", raw.get("named_scores"))
    if isinstance(named, dict):
        for key, value in cast(dict[str, object], named).items():
            if not key.strip():
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            number = optional_nonneg_float(value, what="named score")
            if number is None:
                continue
            rows.append(
                mapped_metric(name=key.strip(), score=number, what="Promptfoo import")
            )
    return tuple(rows)
