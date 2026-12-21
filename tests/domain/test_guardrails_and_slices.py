"""Holm guardrail family and pre-declared slices (ADR 0012)."""

from __future__ import annotations

import pytest
from tests.helpers import paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import (
    CaseResult,
    MetricResult,
    PairedDataset,
    Policy,
    ReasonCode,
    WarningCode,
)

FAST = Policy(n_resamples=21, min_cases=30, seed=42)


def _with_metrics(
    rows: list[CaseResult],
    *,
    baseline: tuple[MetricResult, ...],
    candidate: tuple[MetricResult, ...],
) -> list[CaseResult]:
    out: list[CaseResult] = []
    for row in rows:
        metrics = baseline if row.variant == "baseline" else candidate
        out.append(row.model_copy(update={"metrics": metrics}))
    return out


def test_empty_families_leave_existing_approve_path() -> None:
    dataset = PairedDataset(
        results=tuple(paired_cases(30, baseline_passed=False, candidate_passed=True))
    )
    report = evaluate(dataset, policy=FAST)
    assert report.decision == "APPROVE"
    assert report.guardrails == ()
    assert report.slice_summaries == ()


def test_guardrail_regression_blocks_after_holm() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    nulls = tuple(MetricResult(name=f"g{i}", score=1.0) for i in range(4))
    base_metrics = (*nulls, MetricResult(name="grounding", score=1.0))
    cand_metrics = (*nulls, MetricResult(name="grounding", score=0.0))
    dataset = PairedDataset(
        results=tuple(
            _with_metrics(rows, baseline=base_metrics, candidate=cand_metrics)
        )
    )
    policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("g0", "g1", "g2", "g3", "grounding"),
            "guardrail_alpha": 0.05,
        }
    )
    report = evaluate(dataset, policy=policy)
    assert report.decision == "BLOCK"
    assert ReasonCode.GUARD_REGRESSION in report.reasons
    by_name = {item.name: item for item in report.guardrails}
    assert by_name["grounding"].status == "REGRESSION"
    assert by_name["grounding"].adjusted_p <= 0.05
    assert by_name["g0"].status == "PASS"
    assert by_name["g0"].raw_p == 1.0


def test_null_guardrails_do_not_block() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    metrics = tuple(MetricResult(name=f"g{i}", score=0.5) for i in range(5))
    dataset = PairedDataset(
        results=tuple(_with_metrics(rows, baseline=metrics, candidate=metrics))
    )
    policy = FAST.model_copy(
        update={"guardrail_metrics": tuple(f"g{i}" for i in range(5))}
    )
    report = evaluate(dataset, policy=policy)
    assert ReasonCode.GUARD_REGRESSION not in report.reasons
    assert all(item.status == "PASS" for item in report.guardrails)
    assert report.decision == "APPROVE"


def test_missing_guardrail_metric_is_insufficient_n() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    dataset = PairedDataset(results=tuple(rows))
    policy = FAST.model_copy(update={"guardrail_metrics": ("missing",)})
    report = evaluate(dataset, policy=policy)
    assert report.guardrails[0].status == "INSUFFICIENT_N"
    assert report.guardrails[0].n_cases == 0
    assert ReasonCode.GUARD_REGRESSION not in report.reasons


def test_declared_slice_regression_blocks() -> None:
    improved = paired_cases(30, baseline_passed=False, candidate_passed=True)
    slice_drop = paired_cases(
        20,
        prefix="de",
        baseline_passed=True,
        candidate_passed=False,
        slices=("lang:de",),
    )
    dataset = PairedDataset(results=tuple(improved + slice_drop))
    policy = FAST.model_copy(
        update={"slices": ("lang:de",), "min_slice_n": 20, "strict_slices": False}
    )
    report = evaluate(dataset, policy=policy)
    assert report.decision == "BLOCK"
    assert ReasonCode.SLICE_REGRESSION in report.reasons
    summary = report.slice_summaries[0]
    assert summary.slice_name == "lang:de"
    assert summary.n_cases == 20
    assert summary.status == "REGRESSION"
    assert summary.adjusted_p <= 0.05


def test_declared_slice_pass_when_slice_improves() -> None:
    rows = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        slices=("lang:en",),
    )
    dataset = PairedDataset(results=tuple(rows))
    policy = FAST.model_copy(update={"slices": ("lang:en",), "min_slice_n": 20})
    report = evaluate(dataset, policy=policy)
    assert report.slice_summaries[0].status == "PASS"
    assert ReasonCode.SLICE_REGRESSION not in report.reasons
    assert report.decision == "APPROVE"


def test_insufficient_n_is_warning_when_strict_slices_false() -> None:
    improved = paired_cases(30, baseline_passed=False, candidate_passed=True)
    small = paired_cases(
        5,
        prefix="tiny",
        baseline_passed=True,
        candidate_passed=True,
        slices=("lang:rare",),
    )
    dataset = PairedDataset(results=tuple(improved + small))
    policy = FAST.model_copy(
        update={"slices": ("lang:rare",), "min_slice_n": 20, "strict_slices": False}
    )
    report = evaluate(dataset, policy=policy)
    assert report.slice_summaries[0].status == "INSUFFICIENT_N"
    assert report.slice_summaries[0].n_cases == 5
    assert WarningCode.SLICE_INSUFFICIENT_N in report.warnings
    assert ReasonCode.SLICE_INSUFFICIENT_N not in report.reasons
    assert report.decision == "APPROVE"


def test_insufficient_n_is_inconclusive_when_strict_slices_true() -> None:
    improved = paired_cases(30, baseline_passed=False, candidate_passed=True)
    small = paired_cases(
        5,
        prefix="tiny",
        baseline_passed=True,
        candidate_passed=True,
        slices=("lang:rare",),
    )
    dataset = PairedDataset(results=tuple(improved + small))
    policy = FAST.model_copy(
        update={"slices": ("lang:rare",), "min_slice_n": 20, "strict_slices": True}
    )
    report = evaluate(dataset, policy=policy)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.SLICE_INSUFFICIENT_N in report.reasons
    assert WarningCode.SLICE_INSUFFICIENT_N not in report.warnings


def test_undeclared_slice_tags_are_ignored() -> None:
    rows: list[CaseResult] = []
    rows.extend(paired_cases(30, baseline_passed=False, candidate_passed=True))
    rows.extend(
        paired_cases(
            20,
            prefix="shop",
            baseline_passed=True,
            candidate_passed=False,
            slices=("posthoc",),
        )
    )
    dataset = PairedDataset(results=tuple(rows))
    policy = FAST.model_copy(update={"slices": ("lang:en",), "min_slice_n": 20})
    report = evaluate(dataset, policy=policy)
    assert len(report.slice_summaries) == 1
    assert report.slice_summaries[0].slice_name == "lang:en"
    assert report.slice_summaries[0].status == "INSUFFICIENT_N"
    assert report.slice_summaries[0].n_cases == 0
    assert ReasonCode.SLICE_REGRESSION not in report.reasons


def test_infra_errors_do_not_count_toward_min_slice_n() -> None:
    improved = paired_cases(30, baseline_passed=False, candidate_passed=True)
    valid = paired_cases(
        12,
        prefix="de",
        baseline_passed=True,
        candidate_passed=False,
        slices=("lang:de",),
    )
    infra = paired_cases(
        8,
        prefix="de-infra",
        baseline_passed=None,
        candidate_passed=None,
        baseline_error="timeout",
        candidate_error="timeout",
        slices=("lang:de",),
    )
    dataset = PairedDataset(results=tuple(improved + valid + infra))
    policy = FAST.model_copy(
        update={"slices": ("lang:de",), "min_slice_n": 20, "strict_slices": False}
    )
    report = evaluate(dataset, policy=policy)
    summary = report.slice_summaries[0]
    assert len(valid) // 2 + len(infra) // 2 == 20
    assert summary.n_cases == 12
    assert summary.status == "INSUFFICIENT_N"
    assert WarningCode.SLICE_INSUFFICIENT_N in report.warnings
    assert ReasonCode.SLICE_REGRESSION not in report.reasons


def test_multi_slice_holm_family_adjusts_m_equals_two() -> None:
    improved = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        slices=("lang:en",),
    )
    regress = paired_cases(
        20,
        prefix="de",
        baseline_passed=True,
        candidate_passed=False,
        slices=("lang:de",),
    )
    dataset = PairedDataset(results=tuple(improved + regress))
    policy = FAST.model_copy(
        update={"slices": ("lang:en", "lang:de"), "min_slice_n": 20}
    )
    report = evaluate(dataset, policy=policy)
    by_name = {item.slice_name: item for item in report.slice_summaries}
    assert by_name["lang:de"].status == "REGRESSION"
    assert by_name["lang:en"].status == "PASS"
    assert by_name["lang:de"].adjusted_p == pytest.approx(
        min(1.0, 2.0 * by_name["lang:de"].raw_p)
    )
    assert by_name["lang:en"].adjusted_p >= by_name["lang:en"].raw_p
    assert ReasonCode.SLICE_REGRESSION in report.reasons


def test_holm_excludes_insufficient_slices_from_m() -> None:
    improved = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        slices=("lang:en",),
    )
    tiny = paired_cases(
        5,
        prefix="de",
        baseline_passed=True,
        candidate_passed=False,
        slices=("lang:de",),
    )
    dataset = PairedDataset(results=tuple(improved + tiny))
    policy = FAST.model_copy(
        update={"slices": ("lang:en", "lang:de"), "min_slice_n": 20}
    )
    report = evaluate(dataset, policy=policy)
    by_name = {item.slice_name: item for item in report.slice_summaries}
    assert by_name["lang:de"].status == "INSUFFICIENT_N"
    assert by_name["lang:en"].status == "PASS"
    # m == 1 for the English slice; a lone improvement must not be a regression.
    assert by_name["lang:en"].adjusted_p == by_name["lang:en"].raw_p
