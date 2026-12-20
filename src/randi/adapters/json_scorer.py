"""Deterministic JSON exact-match scorer. Token-free, stdlib only."""

from __future__ import annotations

import json
from collections.abc import Callable

from randi.domain.digests import canonical_json_bytes, sha256_json
from randi.domain.errors import ContractError
from randi.domain.infra import INFRA_MALFORMED_OUTPUT
from randi.domain.scoring import ScoreOutcome

JSON_EXACT_SPEC = "json-exact/v1"


class JsonExactScorer:
    def scorer_digest(self) -> str:
        return sha256_json({"scorer": JSON_EXACT_SPEC})

    def score(self, output: bytes, expected: object) -> ScoreOutcome:
        parsed = _parse_json_output(output)
        if parsed is _INVALID:
            return ScoreOutcome(error=INFRA_MALFORMED_OUTPUT)
        if parsed is None and expected is not None:
            return ScoreOutcome(passed=False, abstained=True, correct=None)
        try:
            if canonical_json_bytes(parsed) == canonical_json_bytes(expected):
                return ScoreOutcome(passed=True, abstained=False, correct=True)
        except ContractError:
            return ScoreOutcome(error=INFRA_MALFORMED_OUTPUT)
        return ScoreOutcome(passed=False, abstained=False, correct=False)


class CallableScorer:
    def __init__(
        self,
        fn: Callable[[bytes, object], ScoreOutcome],
        *,
        spec: str,
    ) -> None:
        if not spec.strip():
            raise ContractError("callable scorer spec must be non-empty")
        self._fn = fn
        self._spec = spec

    def scorer_digest(self) -> str:
        return sha256_json({"scorer": "callable", "spec": self._spec})

    def score(self, output: bytes, expected: object) -> ScoreOutcome:
        return self._fn(output, expected)


class _Invalid:
    pass


_INVALID = _Invalid()


def _parse_json_output(output: bytes) -> object | _Invalid:
    if not output:
        return _INVALID
    try:
        text = output.decode("utf-8")
    except UnicodeDecodeError:
        return _INVALID
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return _INVALID
    except RecursionError:
        return _INVALID
