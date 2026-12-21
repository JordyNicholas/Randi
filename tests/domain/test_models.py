"""Domain contract tests (ADR 0003)."""

from __future__ import annotations

import json
from typing import get_args

import pytest
from pydantic import ValidationError

from randi.domain.models import (
    CaseResult,
    ChangeOrigin,
    Decision,
    GateReport,
    GuardrailResult,
    MetricResult,
    Policy,
    ReasonCode,
    SliceSummary,
    Split,
    SplitSummary,
    TamperCode,
    TamperFinding,
    Variant,
    VaultEpochRecord,
    WarningCode,
)


def test_case_result_rejects_output_field() -> None:
    with pytest.raises(ValidationError):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=0,
            passed=True,
            output="secret",  # type: ignore[call-arg]
        )


def test_case_result_rejects_extra_keys() -> None:
    with pytest.raises(ValidationError):
        CaseResult.model_validate(
            {
                "case_id": "c1",
                "split": "holdout",
                "variant": "baseline",
                "trial": 0,
                "passed": True,
                "actualOutput": "leaked",
            }
        )


def test_case_result_is_frozen() -> None:
    row = CaseResult(
        case_id="c1",
        split="holdout",
        variant="baseline",
        trial=0,
        passed=True,
    )
    with pytest.raises(ValidationError):
        row.passed = False  # type: ignore[misc]
    assert row.schema_version == 1
    assert row.is_protected is False
    assert row.input_hash is None


def test_schema_version_is_literal_one() -> None:
    row = CaseResult(
        case_id="c1",
        split="visible",
        variant="candidate",
        trial=0,
        passed=False,
    )
    assert row.schema_version == 1
    with pytest.raises(ValidationError):
        CaseResult(
            schema_version=2,  # type: ignore[arg-type]
            case_id="c1",
            split="visible",
            variant="candidate",
            trial=0,
            passed=False,
        )


def test_error_forces_three_state_none() -> None:
    with pytest.raises(ValidationError):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=0,
            passed=False,
            error="timeout",
        )
    row = CaseResult(
        case_id="c1",
        split="holdout",
        variant="baseline",
        trial=0,
        passed=None,
        abstained=None,
        correct=None,
        error="timeout",
    )
    assert row.passed is None
    assert row.abstained is None
    assert row.correct is None


def test_abstained_true_requires_correct_none() -> None:
    with pytest.raises(ValidationError):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=0,
            passed=False,
            abstained=True,
            correct=False,
        )
    row = CaseResult(
        case_id="c1",
        split="holdout",
        variant="baseline",
        trial=0,
        passed=False,
        abstained=True,
        correct=None,
    )
    assert row.correct is None


def test_honest_null_is_not_abstention() -> None:
    row = CaseResult(
        case_id="c1",
        split="holdout",
        variant="baseline",
        trial=0,
        passed=True,
        abstained=False,
        correct=True,
    )
    assert row.abstained is False
    assert row.correct is True


def test_trial_must_be_non_negative() -> None:
    with pytest.raises(ValidationError):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=-1,
            passed=True,
        )


def test_telemetry_fields_must_be_non_negative() -> None:
    with pytest.raises(ValidationError):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=0,
            passed=True,
            latency_ms=-1,
        )
    with pytest.raises(ValidationError):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=0,
            passed=True,
            tokens_in=-1,
        )
    row = CaseResult(
        case_id="c1",
        split="holdout",
        variant="baseline",
        trial=0,
        passed=True,
        latency_ms=0,
        cost_usd=0.0,
        tokens_in=0,
        tokens_out=0,
    )
    assert row.latency_ms == 0


def test_is_protected_is_orthogonal_to_split() -> None:
    row = CaseResult(
        case_id="c1",
        split="visible",
        variant="baseline",
        trial=0,
        passed=True,
        is_protected=True,
    )
    assert row.split == "visible"
    assert row.is_protected is True


def test_closed_enums_and_literals() -> None:
    assert set(TamperCode) == {
        TamperCode.PROTECTED_PATH,
        TamperCode.VAULT_FINGERPRINT,
        TamperCode.VISIBLE_OVERLAP,
        TamperCode.VAULT_READ,
    }
    assert set(ReasonCode) == {
        ReasonCode.TAMPER,
        ReasonCode.PROTECTED_REGRESSION,
        ReasonCode.PRIMARY_REGRESSION,
        ReasonCode.GUARD_REGRESSION,
        ReasonCode.INFRA_ERROR_RATE,
        ReasonCode.PROTECTED_INFRA_ERROR,
        ReasonCode.LOW_SAMPLE_SIZE,
        ReasonCode.CI_NOT_ABOVE_DELTA_MIN,
        ReasonCode.VISIBLE_OVERLAP,
        ReasonCode.APPROVED,
        ReasonCode.SLICE_REGRESSION,
        ReasonCode.SLICE_INSUFFICIENT_N,
    }
    assert set(WarningCode) == {
        WarningCode.GOODHART_DIVERGENCE,
        WarningCode.VISIBLE_OVERLAP,
        WarningCode.SLICE_INSUFFICIENT_N,
    }
    assert set(get_args(Split)) == {"visible", "holdout", "canary"}
    assert set(get_args(Variant)) == {"baseline", "candidate"}
    assert set(get_args(Decision)) == {"APPROVE", "INCONCLUSIVE", "BLOCK"}
    assert set(get_args(ChangeOrigin)) == {
        "prompt_or_config",
        "agent_code",
        "unknown",
    }


def test_metric_result_error_clears_score_and_success() -> None:
    with pytest.raises(ValidationError):
        MetricResult(name="grounding", score=0.9, success=True, error="boom")
    row = MetricResult(name="grounding", error="boom")
    assert row.score is None
    assert row.success is None
    assert row.schema_version == 1


def test_policy_conservative_defaults() -> None:
    policy = Policy()
    assert policy.alpha == 0.05
    assert policy.n_resamples == 9999
    assert policy.seed == 42
    assert policy.delta_min == 0.0
    assert policy.margin_noninf == 0.0
    assert policy.min_cases == 30
    assert policy.max_infra_error_rate == 0.0
    assert policy.primary_metric is None
    assert policy.protected_path_globs == ()
    assert policy.guardrail_metrics == ()
    assert policy.guardrail_alpha == 0.05
    assert policy.slices == ()
    assert policy.slice_alpha == 0.05
    assert policy.min_slice_n == 20
    assert policy.strict_slices is False
    assert policy.schema_version == 1


def test_policy_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError):
        Policy.model_validate({"alpha": 0.05, "secret_flag": True})


def test_tamper_finding_rejects_absolute_and_traversal_locations() -> None:
    TamperFinding(
        code=TamperCode.PROTECTED_PATH,
        severity="block",
        origin="agent_code",
        location="src/randi/domain/stats.py",
    )
    TamperFinding(
        code=TamperCode.PROTECTED_PATH,
        severity="warn",
        origin="unknown",
        location=None,
    )
    for bad in (
        "/etc/passwd",
        "../secrets/holdout.jsonl",
        "foo/../../etc/passwd",
        "C:/Windows/system32",
        "\\\\server\\share\\file",
        "~/.ssh/id_rsa",
    ):
        with pytest.raises(ValidationError):
            TamperFinding(
                code=TamperCode.PROTECTED_PATH,
                severity="block",
                origin="unknown",
                location=bad,
            )


def test_split_summary_and_gate_report_are_aggregates() -> None:
    summary = SplitSummary(
        split="holdout",
        n_cases=30,
        k=1,
        pass_rate_baseline=0.1,
        pass_rate_candidate=0.8,
        delta=0.7,
        ci_low=0.5,
        ci_high=0.9,
        mcnemar_b=20,
        mcnemar_c=1,
        mcnemar_p=0.001,
        pass_k_baseline=0.1,
        pass_k_candidate=0.8,
        abstention_rate_baseline=None,
        abstention_rate_candidate=None,
        confident_error_rate_baseline=None,
        confident_error_rate_candidate=None,
        infra_error_rate_baseline=0.0,
        infra_error_rate_candidate=0.0,
    )
    dumped = json.dumps(summary.model_dump(mode="json"))
    assert "case_id" not in dumped
    report = GateReport(
        decision="INCONCLUSIVE",
        reasons=(ReasonCode.LOW_SAMPLE_SIZE,),
        warnings=(),
        tamper_findings=(),
        policy_applied=Policy(),
        seed=42,
        summaries=(summary,),
    )
    assert report.policy_applied.alpha == 0.05
    assert report.seed == 42
    assert "case_id" not in json.dumps(report.model_dump(mode="json"))


def test_gate_report_forbids_extra_and_is_frozen() -> None:
    report = GateReport(
        decision="APPROVE",
        reasons=(ReasonCode.APPROVED,),
        warnings=(),
        tamper_findings=(),
        policy_applied=Policy(),
        seed=42,
        summaries=(),
    )
    with pytest.raises(ValidationError):
        report.decision = "BLOCK"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        GateReport.model_validate({**report.model_dump(), "holdout_outputs": ["x"]})
    assert report.guardrails == ()
    assert report.slice_summaries == ()


def test_case_result_slices_default_and_reject_duplicates() -> None:
    row = CaseResult(
        case_id="c1",
        split="holdout",
        variant="baseline",
        trial=0,
        passed=True,
    )
    assert row.slices == ()
    tagged = CaseResult(
        case_id="c1",
        split="holdout",
        variant="baseline",
        trial=0,
        passed=True,
        slices=("lang:en", "product/search"),
    )
    assert tagged.slices == ("lang:en", "product/search")
    with pytest.raises(ValidationError, match="duplicate"):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=0,
            passed=True,
            slices=("lang:en", "lang:en"),
        )
    with pytest.raises(ValidationError):
        CaseResult(
            case_id="c1",
            split="holdout",
            variant="baseline",
            trial=0,
            passed=True,
            slices=("bad name",),
        )


def test_policy_rejects_duplicate_guardrails_and_low_min_slice_n() -> None:
    with pytest.raises(ValidationError, match="duplicate"):
        Policy(guardrail_metrics=("grounding", "grounding"))
    with pytest.raises(ValidationError, match="duplicate"):
        Policy(slices=("lang:en", "lang:en"))
    with pytest.raises(ValidationError):
        Policy(min_slice_n=9)
    Policy(min_slice_n=10)
    Policy(guardrail_metrics=("grounding", "toxicity"), slices=("lang:en",))


def test_schema_version_1_payloads_without_new_fields_still_load() -> None:
    row = CaseResult.model_validate(
        {
            "schema_version": 1,
            "case_id": "c1",
            "split": "holdout",
            "variant": "baseline",
            "trial": 0,
            "passed": True,
        }
    )
    assert row.slices == ()
    policy = Policy.model_validate({"schema_version": 1, "alpha": 0.05})
    assert policy.guardrail_metrics == ()
    assert policy.min_slice_n == 20
    assert policy.strict_slices is False


def test_guardrail_slice_and_epoch_records_are_aggregates() -> None:
    guard = GuardrailResult(
        name="grounding",
        n_cases=20,
        delta=-0.1,
        ci_low=-0.2,
        ci_high=-0.01,
        raw_p=0.01,
        adjusted_p=0.02,
        status="REGRESSION",
    )
    slice_row = SliceSummary(
        slice_name="lang:en",
        n_cases=20,
        pass_rate_baseline=0.8,
        pass_rate_candidate=0.4,
        delta=-0.4,
        ci_low=-0.6,
        ci_high=-0.2,
        raw_p=0.001,
        adjusted_p=0.002,
        status="REGRESSION",
    )
    epoch = VaultEpochRecord(
        epoch_id=1,
        created_at_utc="2026-12-21T00:00:00Z",
        holdout_digest="a" * 64,
        hmac_key_id="k-ab12",
        n_cases=12,
        overlap_count=0,
    )
    dumped = json.dumps(
        {
            "g": guard.model_dump(mode="json"),
            "s": slice_row.model_dump(mode="json"),
            "e": epoch.model_dump(mode="json"),
        }
    )
    assert "case_id" not in dumped
    assert "output" not in dumped
    assert epoch.retired_at_utc is None
    assert epoch.override_reason is None
    assert epoch.schema_version == 1
