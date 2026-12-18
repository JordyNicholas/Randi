"""DeepEvalRunAdapter: injected metrics, fail-closed errors, zero leak."""

from __future__ import annotations

import math

import pytest

from randi.adapters.deepeval_run import DeepEvalRunAdapter, MetricSample
from randi.domain.errors import ContractError
from randi.domain.infra import INFRA_ERROR, INFRA_MALFORMED_OUTPUT

HOLDOUT = "SEALED_HOLDOUT_TEXT_MUST_NOT_LEAK"
CANDIDATE_OUTPUT = "CANDIDATE_RAW_OUTPUT_MUST_NOT_LEAK"


def _pass(actual: str, expected: object) -> MetricSample:
    del actual, expected
    return MetricSample(name="groundedness", score=0.9, success=True, threshold=0.7)


def _fail(actual: str, expected: object) -> MetricSample:
    del actual, expected
    return MetricSample(name="groundedness", score=0.1, success=False, threshold=0.7)


def test_injected_metric_scores_without_deepeval() -> None:
    scorer = DeepEvalRunAdapter(metrics=(_pass,))
    outcome = scorer.score(b'{"ok": true}', {"value": 1})
    assert outcome.passed is True
    assert outcome.correct is True
    assert outcome.error is None
    assert scorer.scorer_digest() == scorer.scorer_digest()


def test_injected_metric_can_fail() -> None:
    scorer = DeepEvalRunAdapter(metrics=(_fail,))
    outcome = scorer.score(b'{"ok": false}', {"value": 1})
    assert outcome.passed is False
    assert outcome.error is None


def test_non_finite_score_is_malformed_output() -> None:
    def nan_metric(actual: str, expected: object) -> MetricSample:
        del actual, expected
        return MetricSample(name="x", score=math.nan, success=True)

    scorer = DeepEvalRunAdapter(metrics=(nan_metric,))
    outcome = scorer.score(CANDIDATE_OUTPUT.encode(), HOLDOUT)
    assert outcome.error == INFRA_MALFORMED_OUTPUT
    assert outcome.passed is None
    assert HOLDOUT not in str(outcome.error)
    assert CANDIDATE_OUTPUT not in str(outcome)


def test_exception_is_infra_error_without_leak() -> None:
    def boom(actual: str, expected: object) -> MetricSample:
        raise RuntimeError(f"judge saw {actual} vs {expected}")

    scorer = DeepEvalRunAdapter(metrics=(boom,))
    outcome = scorer.score(CANDIDATE_OUTPUT.encode(), HOLDOUT)
    assert outcome.error == INFRA_ERROR
    assert outcome.passed is None
    assert HOLDOUT not in str(outcome)
    assert CANDIDATE_OUTPUT not in str(outcome)
    assert "judge saw" not in str(outcome)


def test_timeout_is_infra_error() -> None:
    def hang(actual: str, expected: object) -> MetricSample:
        del actual, expected
        raise TimeoutError("metric timed out")

    scorer = DeepEvalRunAdapter(metrics=(hang,))
    outcome = scorer.score(b"x", "y")
    assert outcome.error == INFRA_ERROR
    assert outcome.passed is None


def test_missing_deepeval_is_contract_error() -> None:
    with pytest.raises(ContractError, match="deepeval is not installed") as exc_info:
        DeepEvalRunAdapter()
    assert HOLDOUT not in str(exc_info.value)
    assert CANDIDATE_OUTPUT not in str(exc_info.value)


def test_positional_expected_id_is_rejected() -> None:
    scorer = DeepEvalRunAdapter(metrics=(_pass,))
    with pytest.raises(ContractError, match="positional"):
        scorer.score(b"{}", {"case_id": "test_case_3", "value": 1})


def test_empty_injected_metrics_are_rejected() -> None:
    with pytest.raises(ContractError, match="at least one metric"):
        DeepEvalRunAdapter(metrics=())
