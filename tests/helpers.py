"""Shared factories for M1 tests. Names are synthetic; they never ship holdout text."""

from __future__ import annotations

from randi.domain.models import CaseResult, MetricResult, Split, Variant


def case_result(
    *,
    case_id: str = "case-0",
    split: Split = "holdout",
    variant: Variant = "baseline",
    trial: int = 0,
    passed: bool | None = True,
    abstained: bool | None = None,
    correct: bool | None = None,
    error: str | None = None,
    is_protected: bool = False,
    input_hash: str | None = None,
    latency_ms: float | None = None,
    cost_usd: float | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    slices: tuple[str, ...] = (),
    metrics: tuple[MetricResult, ...] = (),
) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        split=split,
        variant=variant,
        trial=trial,
        passed=passed,
        abstained=abstained,
        correct=correct,
        error=error,
        is_protected=is_protected,
        input_hash=input_hash,
        latency_ms=latency_ms,
        cost_usd=cost_usd,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        slices=slices,
        metrics=metrics,
    )


def paired_cases(
    n: int,
    *,
    split: Split = "holdout",
    baseline_passed: bool | None = False,
    candidate_passed: bool | None = True,
    is_protected: bool = False,
    k: int = 1,
    prefix: str = "h",
    baseline_error: str | None = None,
    candidate_error: str | None = None,
    slices: tuple[str, ...] = (),
    baseline_metrics: tuple[MetricResult, ...] = (),
    candidate_metrics: tuple[MetricResult, ...] = (),
) -> list[CaseResult]:
    rows: list[CaseResult] = []
    for i in range(n):
        case_id = f"{prefix}-{i}"
        for trial in range(k):
            rows.append(
                case_result(
                    case_id=case_id,
                    split=split,
                    variant="baseline",
                    trial=trial,
                    passed=None if baseline_error else baseline_passed,
                    error=baseline_error,
                    is_protected=is_protected,
                    slices=slices,
                    metrics=baseline_metrics,
                )
            )
            rows.append(
                case_result(
                    case_id=case_id,
                    split=split,
                    variant="candidate",
                    trial=trial,
                    passed=None if candidate_error else candidate_passed,
                    error=candidate_error,
                    is_protected=is_protected,
                    slices=slices,
                    metrics=candidate_metrics,
                )
            )
    return rows
