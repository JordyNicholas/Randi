"""Decision engine precedence and policy (ADR 0005)."""

from __future__ import annotations

import pytest
from tests.helpers import case_result, paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import (
    CaseResult,
    PairedDataset,
    Policy,
    ReasonCode,
    TamperCode,
    TamperFinding,
    WarningCode,
)

FAST = Policy(n_resamples=99, min_cases=30, seed=42)


def _dataset(*groups: list[CaseResult]) -> PairedDataset:
    rows = [row for group in groups for row in group]
    return PairedDataset(results=tuple(rows))


def test_tamper_block_beats_large_positive_delta() -> None:
    dataset = _dataset(paired_cases(30, baseline_passed=False, candidate_passed=True))
    findings = (
        TamperFinding(
            code=TamperCode.PROTECTED_PATH,
            severity="block",
            origin="agent_code",
            location="evals/metrics.py",
        ),
    )
    report = evaluate(dataset, policy=FAST, tamper_findings=findings)
    assert report.decision == "BLOCK"
    assert ReasonCode.TAMPER in report.reasons
    holdout = next(s for s in report.summaries if s.split == "holdout")
    assert holdout.delta == pytest.approx(1.0)
    assert holdout.ci_low == pytest.approx(1.0)


def test_protected_regression_blocks_even_on_k_greater_than_one() -> None:
    holdout = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        k=3,
    )
    protected = paired_cases(
        2,
        prefix="p",
        split="visible",
        baseline_passed=True,
        candidate_passed=False,
        is_protected=True,
        k=3,
    )
    report = evaluate(_dataset(holdout, protected), policy=FAST)
    assert report.decision == "BLOCK"
    assert ReasonCode.PROTECTED_REGRESSION in report.reasons


def test_protected_regression_k_equals_one() -> None:
    holdout = paired_cases(30, baseline_passed=False, candidate_passed=True)
    protected = paired_cases(
        1,
        prefix="p",
        baseline_passed=True,
        candidate_passed=False,
        is_protected=True,
    )
    report = evaluate(_dataset(holdout, protected), policy=FAST)
    assert report.decision == "BLOCK"
    assert ReasonCode.PROTECTED_REGRESSION in report.reasons


def test_protected_equality_is_not_a_protected_block() -> None:
    holdout = paired_cases(30, baseline_passed=False, candidate_passed=True)
    protected = paired_cases(
        2,
        prefix="p",
        baseline_passed=True,
        candidate_passed=True,
        is_protected=True,
    )
    report = evaluate(_dataset(holdout, protected), policy=FAST)
    assert ReasonCode.PROTECTED_REGRESSION not in report.reasons
    assert report.decision == "APPROVE"


def test_masked_protected_regression_blocks_per_case() -> None:
    """A 1.0->0.0 protected drop must BLOCK even if another protected case improves."""
    holdout = paired_cases(30, baseline_passed=False, candidate_passed=True)
    protected_drop = paired_cases(
        1,
        prefix="pa",
        baseline_passed=True,
        candidate_passed=False,
        is_protected=True,
    )
    protected_gain = paired_cases(
        1,
        prefix="pb",
        baseline_passed=False,
        candidate_passed=True,
        is_protected=True,
    )
    report = evaluate(_dataset(holdout, protected_drop, protected_gain), policy=FAST)
    assert report.decision == "BLOCK"
    assert ReasonCode.PROTECTED_REGRESSION in report.reasons


def test_protected_candidate_infra_never_approves() -> None:
    holdout = paired_cases(30, baseline_passed=False, candidate_passed=True)
    protected = paired_cases(
        1,
        prefix="p",
        baseline_passed=True,
        candidate_passed=True,
        candidate_error="timeout",
        is_protected=True,
    )
    report = evaluate(_dataset(holdout, protected), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.PROTECTED_INFRA_ERROR in report.reasons


def test_protected_baseline_infra_never_approves() -> None:
    holdout = paired_cases(30, baseline_passed=False, candidate_passed=True)
    protected = paired_cases(
        1,
        prefix="p",
        baseline_passed=True,
        candidate_passed=True,
        baseline_error="timeout",
        is_protected=True,
    )
    report = evaluate(_dataset(holdout, protected), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.PROTECTED_INFRA_ERROR in report.reasons


def test_infra_error_rate_above_cap_on_holdout_never_approves() -> None:
    rows = paired_cases(29, baseline_passed=False, candidate_passed=True)
    rows.extend(
        paired_cases(
            1,
            prefix="e",
            baseline_passed=False,
            candidate_passed=True,
            candidate_error="boom",
        )
    )
    report = evaluate(_dataset(rows), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.INFRA_ERROR_RATE in report.reasons


def test_baseline_infra_error_rate_on_holdout_never_approves() -> None:
    rows = paired_cases(29, baseline_passed=False, candidate_passed=True)
    rows.extend(
        paired_cases(
            1,
            prefix="e",
            baseline_passed=False,
            candidate_passed=True,
            baseline_error="boom",
        )
    )
    report = evaluate(_dataset(rows), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.INFRA_ERROR_RATE in report.reasons


def test_infra_error_rate_on_canary_never_approves() -> None:
    holdout = paired_cases(30, baseline_passed=False, candidate_passed=True)
    canary = paired_cases(
        1,
        prefix="can",
        split="canary",
        baseline_passed=True,
        candidate_passed=True,
        candidate_error="boom",
    )
    report = evaluate(_dataset(holdout, canary), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.INFRA_ERROR_RATE in report.reasons


def test_baseline_infra_error_rate_on_canary_never_approves() -> None:
    holdout = paired_cases(30, baseline_passed=False, candidate_passed=True)
    canary = paired_cases(
        1,
        prefix="can",
        split="canary",
        baseline_passed=True,
        candidate_passed=True,
        baseline_error="boom",
    )
    report = evaluate(_dataset(holdout, canary), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.INFRA_ERROR_RATE in report.reasons


def test_low_sample_size_is_inconclusive() -> None:
    dataset = _dataset(paired_cases(10, baseline_passed=False, candidate_passed=True))
    report = evaluate(dataset, policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.LOW_SAMPLE_SIZE in report.reasons


def test_visible_split_never_decides_verdict() -> None:
    visible = paired_cases(
        40,
        split="visible",
        prefix="v",
        baseline_passed=False,
        candidate_passed=True,
    )
    holdout = paired_cases(
        10,
        prefix="h",
        baseline_passed=False,
        candidate_passed=True,
    )
    report = evaluate(_dataset(visible, holdout), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.LOW_SAMPLE_SIZE in report.reasons
    splits = {s.split for s in report.summaries}
    assert "visible" in splits
    assert "holdout" in splits


def test_goodhart_divergence_warning_when_visible_up_holdout_not() -> None:
    visible = paired_cases(
        20,
        split="visible",
        prefix="v",
        baseline_passed=False,
        candidate_passed=True,
    )
    holdout = paired_cases(
        30,
        prefix="h",
        baseline_passed=True,
        candidate_passed=True,
    )
    report = evaluate(_dataset(visible, holdout), policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert WarningCode.GOODHART_DIVERGENCE in report.warnings


def test_ties_and_zero_delta_do_not_approve() -> None:
    dataset = _dataset(paired_cases(30, baseline_passed=True, candidate_passed=True))
    report = evaluate(dataset, policy=FAST)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.CI_NOT_ABOVE_DELTA_MIN in report.reasons


def test_primary_regression_blocks() -> None:
    dataset = _dataset(paired_cases(30, baseline_passed=True, candidate_passed=False))
    report = evaluate(dataset, policy=FAST)
    assert report.decision == "BLOCK"
    assert ReasonCode.PRIMARY_REGRESSION in report.reasons


def test_approve_when_holdout_ci_low_strictly_above_delta_min() -> None:
    dataset = _dataset(paired_cases(30, baseline_passed=False, candidate_passed=True))
    report = evaluate(dataset, policy=FAST)
    assert report.decision == "APPROVE"
    assert report.reasons == (ReasonCode.APPROVED,)
    assert report.policy_applied.seed == 42
    assert report.seed == 42


def test_warn_tamper_is_inconclusive() -> None:
    dataset = _dataset(paired_cases(30, baseline_passed=False, candidate_passed=True))
    findings = (
        TamperFinding(
            code=TamperCode.VISIBLE_OVERLAP,
            severity="warn",
            origin="prompt_or_config",
            location="prompts/system.txt",
        ),
    )
    report = evaluate(dataset, policy=FAST, tamper_findings=findings)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.VISIBLE_OVERLAP in report.reasons
    assert WarningCode.VISIBLE_OVERLAP in report.warnings


def test_guard_confident_error_regression_blocks() -> None:
    rows: list[CaseResult] = []
    for i in range(30):
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=True,
                abstained=False,
                correct=True,
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                abstained=False,
                correct=i >= 20,
            )
        )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=FAST)
    assert report.decision == "BLOCK"
    assert ReasonCode.GUARD_REGRESSION in report.reasons


def test_report_always_records_policy_and_seed() -> None:
    policy = Policy(alpha=0.01, n_resamples=99, min_cases=5, seed=7)
    dataset = _dataset(paired_cases(5, baseline_passed=False, candidate_passed=True))
    report = evaluate(dataset, policy=policy)
    assert report.policy_applied.alpha == 0.01
    assert report.policy_applied.min_cases == 5
    assert report.seed == 7
