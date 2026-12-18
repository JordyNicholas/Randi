"""Trusted holdout evaluation: vault + runner + scorer + cache + policy."""

from __future__ import annotations

from collections.abc import Sequence

from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.infra import (
    CACHE_SCHEMA_VERSION,
    INFRA_NONZERO_EXIT,
    INFRA_OUTPUT_TRUNCATED,
    INFRA_TIMEOUT,
    TRUSTED_RUN_SOURCE,
)
from randi.domain.models import (
    CaseResult,
    GateReport,
    PairedDataset,
    Policy,
    TamperFinding,
    Variant,
)
from randi.domain.scoring import ScoreOutcome
from randi.domain.sealed import SealedCase
from randi.ports import AppRunner, HoldoutVault, InvocationOutcome, ResultCache, Scorer


def run_trusted(
    *,
    vault: HoldoutVault,
    runner: AppRunner,
    scorer: Scorer,
    cache: ResultCache,
    baseline_argv: Sequence[str],
    candidate_argv: Sequence[str],
    k: int,
    policy: Policy | None = None,
    tamper_findings: Sequence[TamperFinding] = (),
) -> GateReport:
    if k < 1:
        raise ContractError("k must be >= 1")
    applied = policy if policy is not None else Policy()
    cases = vault.load_cases()
    vault.consume_query()
    scorer_digest = scorer.scorer_digest()
    baseline_digest = runner.runner_digest(baseline_argv)
    candidate_digest = runner.runner_digest(candidate_argv)
    results: list[CaseResult] = []
    variants: tuple[tuple[Variant, Sequence[str], str], ...] = (
        ("baseline", baseline_argv, baseline_digest),
        ("candidate", candidate_argv, candidate_digest),
    )
    for variant, argv, runner_digest in variants:
        results.extend(
            _run_variant(
                cases=cases,
                vault=vault,
                runner=runner,
                scorer=scorer,
                cache=cache,
                argv=argv,
                variant=variant,
                runner_digest=runner_digest,
                scorer_digest=scorer_digest,
                k=k,
            )
        )
    dataset = PairedDataset(results=tuple(results))
    return evaluate(
        dataset,
        policy=applied,
        tamper_findings=tamper_findings,
        source=TRUSTED_RUN_SOURCE,
    )


def _run_variant(
    *,
    cases: Sequence[SealedCase],
    vault: HoldoutVault,
    runner: AppRunner,
    scorer: Scorer,
    cache: ResultCache,
    argv: Sequence[str],
    variant: Variant,
    runner_digest: str,
    scorer_digest: str,
    k: int,
) -> list[CaseResult]:
    rows: list[CaseResult] = []
    for case in cases:
        case_digest = vault.case_digest(case)
        if not vault.verify_digest(case, case_digest):
            raise ContractError("case digest verification failed")
        for trial in range(k):
            cached = cache.get(
                case_digest=case_digest,
                runner_digest=runner_digest,
                scorer_digest=scorer_digest,
                trial_index=trial,
                schema_version=CACHE_SCHEMA_VERSION,
            )
            if cached is not None:
                _require_cached_match(cached, case=case, variant=variant, trial=trial)
                rows.append(cached)
                continue
            outcome = runner.invoke(argv, case.stdin_bytes())
            result = _to_case_result(
                case=case,
                variant=variant,
                trial=trial,
                outcome=outcome,
                scorer=scorer,
            )
            cache.put(
                case_digest=case_digest,
                runner_digest=runner_digest,
                scorer_digest=scorer_digest,
                trial_index=trial,
                schema_version=CACHE_SCHEMA_VERSION,
                result=result,
            )
            rows.append(result)
    return rows


def _require_cached_match(
    cached: CaseResult, *, case: SealedCase, variant: Variant, trial: int
) -> None:
    if (
        cached.case_id != case.case_id
        or cached.split != case.split
        or cached.is_protected != case.is_protected
        or cached.variant != variant
        or cached.trial != trial
    ):
        raise ContractError("cached result is invalid")


def _to_case_result(
    *,
    case: SealedCase,
    variant: Variant,
    trial: int,
    outcome: InvocationOutcome,
    scorer: Scorer,
) -> CaseResult:
    infra = _infra_code(outcome)
    if infra is not None:
        return CaseResult(
            case_id=case.case_id,
            split=case.split,
            variant=variant,
            trial=trial,
            passed=None,
            abstained=None,
            correct=None,
            error=infra,
            is_protected=case.is_protected,
            input_hash=case.input_hash(),
            latency_ms=outcome.latency_ms,
        )
    scored: ScoreOutcome = scorer.score(outcome.stdout, case.expected)
    return CaseResult(
        case_id=case.case_id,
        split=case.split,
        variant=variant,
        trial=trial,
        passed=scored.passed,
        abstained=scored.abstained,
        correct=scored.correct,
        error=scored.error,
        is_protected=case.is_protected,
        input_hash=case.input_hash(),
        latency_ms=outcome.latency_ms,
    )


def _infra_code(outcome: InvocationOutcome) -> str | None:
    if outcome.timed_out:
        return INFRA_TIMEOUT
    if outcome.truncated:
        return INFRA_OUTPUT_TRUNCATED
    if outcome.returncode != 0:
        return INFRA_NONZERO_EXIT
    return None
