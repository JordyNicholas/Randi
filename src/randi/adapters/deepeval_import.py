"""DeepEval **import** adapter (EvalResultSource). No `deepeval` dependency.

Serialized DeepEval 4.3.x test-run JSON is mapped to `CaseResult` at the
boundary. `actual_output` / `input` / `expected_output` / context fields are
stripped and never stored. An explicit `case_id` is required (ADR 0002, 0003).
Import mode is for `visible` or local use, not a trusted holdout producer.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from randi.adapters.deepeval_ids import is_positional_case_id
from randi.domain.errors import ContractError
from randi.domain.models import CaseResult, MetricResult, Split, Variant
from randi.domain.paths import read_text_limited

_LEAKY_KEYS = frozenset(
    {
        "input",
        "actual_output",
        "actualoutput",
        "expected_output",
        "expectedoutput",
        "retrieval_context",
        "retrievalcontext",
        "context",
        "output",
        "turns",
        "reason",
        "verboselogs",
        "verbose_logs",
        "expected_tools",
        "expectedtools",
        "tools_called",
        "toolscalled",
    }
)
_CASE_LIST_KEYS = (
    "test_results",
    "testResults",
    "test_cases",
    "testCases",
)


class DeepEvalImportAdapter:
    """Read a DeepEval test-run JSON (or JSONL) file into `CaseResult` rows."""

    def __init__(self, path: Path, *, variant: Variant | None = None) -> None:
        self._path = path
        self._variant: Variant | None = variant

    def load(self) -> tuple[CaseResult, ...]:
        text = read_text_limited(self._path, what="DeepEval import")
        rows = _parse_payload(text, variant=self._variant)
        if not rows:
            raise ContractError("DeepEval import contained no test cases")
        for row in rows:
            assert_no_leaky_fields(row)
        return tuple(rows)


def _parse_payload(
    text: str, *, variant: Variant | None = None
) -> tuple[CaseResult, ...]:
    stripped = text.strip()
    if not stripped:
        raise ContractError("DeepEval import is empty")
    try:
        payload: object = json.loads(stripped)
    except RecursionError as exc:
        raise ContractError("DeepEval import is malformed JSON") from exc
    except json.JSONDecodeError:
        return _parse_jsonl(text, variant=variant)
    if isinstance(payload, list):
        items = cast(list[object], payload)
        return tuple(
            _case_from_mapping(item, index=index, variant=variant)
            for index, item in enumerate(items)
        )
    if isinstance(payload, dict):
        return _cases_from_object(cast(dict[str, object], payload), variant=variant)
    raise ContractError("DeepEval import must be an object, array, or JSONL")


def _parse_jsonl(text: str, *, variant: Variant | None) -> tuple[CaseResult, ...]:
    rows: list[CaseResult] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            item: object = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ContractError(
                f"DeepEval import line {line_no} is malformed JSON"
            ) from exc
        except RecursionError as exc:
            raise ContractError(
                f"DeepEval import line {line_no} is malformed JSON"
            ) from exc
        rows.append(_case_from_mapping(item, index=line_no - 1, variant=variant))
    return tuple(rows)


def _cases_from_object(
    payload: dict[str, object], *, variant: Variant | None
) -> tuple[CaseResult, ...]:
    for key in _CASE_LIST_KEYS:
        nested = payload.get(key)
        if isinstance(nested, list):
            items = cast(list[object], nested)
            return tuple(
                _case_from_mapping(item, index=index, variant=variant)
                for index, item in enumerate(items)
            )
    return (_case_from_mapping(payload, index=0, variant=variant),)


def _case_from_mapping(
    payload: object, *, index: int, variant: Variant | None
) -> CaseResult:
    if not isinstance(payload, dict):
        raise ContractError(f"DeepEval test case {index} must be an object")
    raw = cast(dict[str, object], payload)
    case_id = _require_case_id(raw, index=index)
    split = _optional_split(raw, index=index)
    trial = _optional_int(raw, "trial", default=0, index=index)
    if trial < 0:
        raise ContractError(f"DeepEval test case {index}: trial must be >= 0")
    is_protected = _optional_bool(raw, "is_protected", default=False, index=index)
    abstained = _optional_bool_or_none(raw, "abstained", index=index)
    correct = _optional_bool_or_none(raw, "correct", index=index)
    error = _optional_str(raw, "error")
    passed = _map_passed(raw, error=error)
    resolved_variant = _resolve_variant(raw, variant=variant, index=index)
    metrics = _map_metrics(raw)
    cost = _optional_float(raw, ("cost_usd", "tokenCost", "token_cost"))
    latency_s = _optional_float(
        raw, ("completionTime", "completion_time", "runDuration", "run_duration")
    )
    latency_ms = None if latency_s is None else latency_s * 1000.0
    tokens_in = _optional_int_opt(raw, ("tokens_in", "inputTokens", "input_tokens"))
    tokens_out = _optional_int_opt(raw, ("tokens_out", "outputTokens", "output_tokens"))
    input_hash = _optional_str(raw, "input_hash") or _hash_input_then_drop(raw)
    try:
        return CaseResult(
            case_id=case_id,
            split=split,
            variant=resolved_variant,
            trial=trial,
            passed=passed,
            abstained=None if error is not None else abstained,
            correct=None if error is not None else correct,
            error=error,
            is_protected=is_protected,
            input_hash=input_hash,
            metrics=metrics,
            latency_ms=latency_ms if latency_ms is None or latency_ms >= 0 else None,
            cost_usd=cost if cost is None or cost >= 0 else None,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )
    except (ValidationError, ValueError) as exc:
        raise ContractError(
            f"DeepEval test case {index} failed schema mapping"
        ) from exc


def _require_case_id(raw: dict[str, object], *, index: int) -> str:
    meta = _metadata(raw)
    candidates = (
        raw.get("case_id"),
        meta.get("case_id"),
        raw.get("caseId"),
        meta.get("caseId"),
    )
    case_id: str | None = None
    for item in candidates:
        if isinstance(item, str) and item.strip():
            case_id = item.strip()
            break
    if case_id is None:
        raise ContractError(
            f"DeepEval test case {index}: explicit case_id is required "
            "(top-level or additional_metadata/metadata); positional ids "
            "are rejected"
        )
    if is_positional_case_id(case_id):
        raise ContractError(
            f"DeepEval test case {index}: positional case_id is not allowed"
        )
    name = raw.get("name")
    if (
        isinstance(name, str)
        and is_positional_case_id(name)
        and case_id == name.strip()
    ):
        raise ContractError(
            f"DeepEval test case {index}: positional case_id is not allowed"
        )
    return case_id


def _optional_split(raw: dict[str, object], *, index: int) -> Split:
    meta = _metadata(raw)
    value = raw.get("split", meta.get("split", "visible"))
    if value == "visible":
        return "visible"
    if value == "holdout":
        return "holdout"
    if value == "canary":
        return "canary"
    raise ContractError(
        f"DeepEval test case {index}: split must be visible, holdout, or canary"
    )


def _resolve_variant(
    raw: dict[str, object], *, variant: Variant | None, index: int
) -> Variant:
    meta = _metadata(raw)
    existing = raw.get("variant", meta.get("variant"))
    if variant is not None:
        if existing is not None and existing != variant:
            raise ContractError(
                f"DeepEval test case {index}: variant does not match source variant"
            )
        return variant
    if existing == "baseline":
        return "baseline"
    if existing == "candidate":
        return "candidate"
    raise ContractError(f"DeepEval test case {index}: variant is required")


def _map_passed(raw: dict[str, object], *, error: str | None) -> bool | None:
    if error is not None:
        return None
    meta = _metadata(raw)
    if "passed" in raw or "passed" in meta:
        value = raw.get("passed", meta.get("passed"))
        if value is None:
            return None
        if isinstance(value, bool):
            return value
    success = raw.get("success")
    if isinstance(success, bool):
        metrics = _metric_dicts(raw)
        if (
            not success
            and metrics
            and all(_metric_has_error(metric) for metric in metrics)
        ):
            return None
        return success
    metrics = _metric_dicts(raw)
    if not metrics:
        return None
    if any(_metric_has_error(metric) for metric in metrics) and all(
        metric.get("success") is not True for metric in metrics
    ):
        return None
    return all(metric.get("success") is True for metric in metrics)


def _map_metrics(raw: dict[str, object]) -> tuple[MetricResult, ...]:
    rows: list[MetricResult] = []
    for item in _metric_dicts(raw):
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        error = item.get("error")
        error_s = error.strip() if isinstance(error, str) and error.strip() else None
        score = item.get("score")
        threshold = item.get("threshold")
        success = item.get("success")
        try:
            rows.append(
                MetricResult(
                    name=name.strip(),
                    score=None
                    if error_s is not None
                    else (float(score) if isinstance(score, (int, float)) else None),
                    threshold=(
                        float(threshold)
                        if isinstance(threshold, (int, float))
                        else None
                    ),
                    success=None
                    if error_s is not None
                    else (success if isinstance(success, bool) else None),
                    error=error_s,
                )
            )
        except (TypeError, ValueError, ValidationError):
            continue
    return tuple(rows)


def _metric_dicts(raw: dict[str, object]) -> list[dict[str, object]]:
    blob = raw.get("metricsData", raw.get("metrics_data", raw.get("metrics")))
    if not isinstance(blob, list):
        return []
    rows: list[dict[str, object]] = []
    for item in cast(list[object], blob):
        if isinstance(item, dict):
            rows.append(cast(dict[str, object], item))
    return rows


def _metric_has_error(metric: dict[str, object]) -> bool:
    error = metric.get("error")
    return isinstance(error, str) and bool(error.strip())


def _metadata(raw: dict[str, object]) -> dict[str, object]:
    for key in ("additional_metadata", "additionalMetadata", "metadata"):
        blob = raw.get(key)
        if isinstance(blob, dict):
            return cast(dict[str, object], blob)
    return {}


def _hash_input_then_drop(raw: dict[str, object]) -> str | None:
    """Hash input if present, then drop it. Never store the raw string."""
    value = raw.get("input")
    if not isinstance(value, str) or not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _optional_bool(
    raw: dict[str, object], field: str, *, default: bool, index: int
) -> bool:
    meta = _metadata(raw)
    value = raw.get(field, meta.get(field, default))
    if not isinstance(value, bool):
        raise ContractError(f"DeepEval test case {index}: {field} must be a boolean")
    return value


def _optional_bool_or_none(
    raw: dict[str, object], field: str, *, index: int
) -> bool | None:
    meta = _metadata(raw)
    if field not in raw and field not in meta:
        return None
    value = raw.get(field, meta.get(field))
    if value is None:
        return None
    if not isinstance(value, bool):
        raise ContractError(f"DeepEval test case {index}: {field} must be a boolean")
    return value


def _optional_str(raw: dict[str, object], field: str) -> str | None:
    meta = _metadata(raw)
    value = raw.get(field, meta.get(field))
    if isinstance(value, str) and value.strip():
        return value
    return None


def _optional_int(
    raw: dict[str, object], field: str, *, default: int, index: int
) -> int:
    meta = _metadata(raw)
    value = raw.get(field, meta.get(field, default))
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"DeepEval test case {index}: {field} must be an integer")
    return value


def _optional_int_opt(raw: dict[str, object], keys: tuple[str, ...]) -> int | None:
    meta = _metadata(raw)
    for key in keys:
        value = raw.get(key, meta.get(key))
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and value >= 0:
            return value
    return None


def _optional_float(raw: dict[str, object], keys: tuple[str, ...]) -> float | None:
    meta = _metadata(raw)
    for key in keys:
        value = raw.get(key, meta.get(key))
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return float(value)
    return None


def assert_no_leaky_fields(row: CaseResult) -> None:
    dumped = row.model_dump()
    keys = {key.lower() for key in dumped}
    if keys & _LEAKY_KEYS:
        raise ContractError("CaseResult must not retain DeepEval payload fields")
