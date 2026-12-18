"""DeepEval **run** adapter (Scorer). Optional `deepeval`; tests inject metrics."""

from __future__ import annotations

import importlib
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from randi.adapters.deepeval_ids import reject_positional_expected
from randi.domain.digests import sha256_json
from randi.domain.errors import ContractError
from randi.domain.infra import INFRA_ERROR, INFRA_MALFORMED_OUTPUT
from randi.domain.scoring import ScoreOutcome

DEEPEVAL_RUN_SPEC = "deepeval-run/v1"
MetricCallable = Callable[[str, object], "MetricSample"]


@dataclass(frozen=True, slots=True)
class MetricSample:
    """One metric observation. Must not include raw output or holdout text."""

    name: str
    score: float | None = None
    success: bool | None = None
    error: str | None = None
    threshold: float | None = None


class DeepEvalRunAdapter:
    """Score ephemeral candidate output in the trusted job.

    DeepEval is never imported at module load. Unit tests inject
    ``metrics`` callables so they stay token-free. Missing ``deepeval``
    without injected metrics is a ``ContractError``.
    """

    def __init__(
        self,
        metrics: Sequence[MetricCallable] | None = None,
        *,
        spec: str = DEEPEVAL_RUN_SPEC,
    ) -> None:
        if not spec.strip():
            raise ContractError("deepeval run scorer spec must be non-empty")
        self._spec = spec.strip()
        if metrics is None:
            self._metrics = _load_optional_deepeval()
        else:
            if not metrics:
                raise ContractError("deepeval run scorer requires at least one metric")
            self._metrics = tuple(metrics)

    def scorer_digest(self) -> str:
        names = tuple(getattr(metric, "__name__", "metric") for metric in self._metrics)
        return sha256_json({"scorer": self._spec, "metrics": names})

    def score(self, output: bytes, expected: object) -> ScoreOutcome:
        reject_positional_expected(expected)
        metrics = self._metrics
        try:
            text = output.decode("utf-8")
        except UnicodeDecodeError:
            return ScoreOutcome(error=INFRA_MALFORMED_OUTPUT)
        samples: list[MetricSample] = []
        for metric in metrics:
            try:
                sample = metric(text, expected)
            except Exception:
                return ScoreOutcome(error=INFRA_ERROR)
            mapped = _normalize_sample(sample)
            if mapped.error is not None:
                return ScoreOutcome(error=_content_free_error(mapped.error))
            if mapped.score is not None and not math.isfinite(mapped.score):
                return ScoreOutcome(error=INFRA_MALFORMED_OUTPUT)
            samples.append(mapped)
        if not samples:
            raise ContractError("deepeval run scorer requires at least one metric")
        successes = [_sample_success(sample) for sample in samples]
        if any(value is None for value in successes):
            return ScoreOutcome(error=INFRA_MALFORMED_OUTPUT)
        passed = all(successes)
        return ScoreOutcome(passed=passed, abstained=False, correct=passed)


def _load_optional_deepeval() -> tuple[MetricCallable, ...]:
    try:
        importlib.import_module("deepeval")
    except ImportError as exc:
        raise ContractError(
            "deepeval is not installed; install it in the trusted job "
            "or inject metric callables"
        ) from exc
    raise ContractError(
        "deepeval is installed but no metric callables were injected; "
        "refusing live LLM metrics without an explicit metric list"
    )


def _normalize_sample(sample: object) -> MetricSample:
    if isinstance(sample, MetricSample):
        return sample
    raise ContractError("deepeval metric callable must return MetricSample")


def _sample_success(sample: MetricSample) -> bool | None:
    if sample.success is not None:
        return sample.success
    if sample.score is not None and sample.threshold is not None:
        if not math.isfinite(sample.threshold):
            return None
        return sample.score >= sample.threshold
    return None


def _content_free_error(error: str) -> str:
    if error == INFRA_MALFORMED_OUTPUT:
        return INFRA_MALFORMED_OUTPUT
    return INFRA_ERROR
