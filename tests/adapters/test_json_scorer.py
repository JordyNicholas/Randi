"""Built-in JSON exact scorer and callable scorer."""

from __future__ import annotations

import pytest

from randi.adapters.json_scorer import CallableScorer, JsonExactScorer
from randi.domain.infra import INFRA_MALFORMED_OUTPUT
from randi.domain.scoring import ScoreOutcome


def test_json_exact_match() -> None:
    scorer = JsonExactScorer()
    outcome = scorer.score(b'{"value": 1}', {"value": 1})
    assert outcome.passed is True
    assert outcome.abstained is False
    assert outcome.correct is True
    assert outcome.error is None


def test_json_mismatch() -> None:
    scorer = JsonExactScorer()
    outcome = scorer.score(b'{"value": 0}', {"value": 1})
    assert outcome.passed is False
    assert outcome.correct is False


def test_json_null_is_abstention() -> None:
    scorer = JsonExactScorer()
    outcome = scorer.score(b"null", {"value": 1})
    assert outcome.abstained is True
    assert outcome.correct is None
    assert outcome.passed is False


def test_malformed_output_is_infra_error() -> None:
    scorer = JsonExactScorer()
    outcome = scorer.score(b"not-json", {"value": 1})
    assert outcome.error == INFRA_MALFORMED_OUTPUT
    assert outcome.passed is None
    empty = scorer.score(b"", {"value": 1})
    assert empty.error == INFRA_MALFORMED_OUTPUT
    nested = scorer.score(("[" * 2000 + "0" + "]" * 2000).encode(), {"value": 1})
    assert nested.error == INFRA_MALFORMED_OUTPUT or nested.passed is False


def test_json_loads_recursion_error_is_malformed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(_text: str) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("randi.adapters.json_scorer.json.loads", boom)
    scorer = JsonExactScorer()
    outcome = scorer.score(b'{"value": 1}', {"value": 1})
    assert outcome.error == INFRA_MALFORMED_OUTPUT


def test_scorer_digest_is_stable() -> None:
    assert JsonExactScorer().scorer_digest() == JsonExactScorer().scorer_digest()


def test_callable_scorer_uses_spec_digest() -> None:
    def always_pass(output: bytes, expected: object) -> ScoreOutcome:
        del output, expected
        return ScoreOutcome(passed=True, abstained=False, correct=True)

    first = CallableScorer(always_pass, spec="always-pass/v1")
    second = CallableScorer(always_pass, spec="always-pass/v2")
    assert first.scorer_digest() != second.scorer_digest()
    assert first.score(b"{}", {}).passed is True
