"""Trusted holdout evaluation: vault + runner + scorer + cache + policy."""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from typing import NamedTuple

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

MAX_WORKERS_MIN = 1
MAX_WORKERS_LIMIT = 32


def require_max_workers(max_workers: int) -> int:
    if (
        isinstance(max_workers, bool)
        or max_workers < MAX_WORKERS_MIN
        or max_workers > MAX_WORKERS_LIMIT
    ):
        raise ContractError("max-workers must be an integer from 1 to 32")
    return max_workers


class _Job(NamedTuple):
    case: SealedCase
    variant: Variant
    trial: int
    argv: Sequence[str]
    runner_digest: str
    case_digest: str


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
    max_workers: int = 1,
) -> GateReport:
    if k < 1:
        raise ContractError("k must be >= 1")
    workers = require_max_workers(max_workers)
    applied = policy if policy is not None else Policy()
    cases = vault.load_cases()
    vault.consume_query()
    scorer_digest = scorer.scorer_digest()
    baseline_digest = runner.runner_digest(baseline_argv)
    candidate_digest = runner.runner_digest(candidate_argv)
    variants: tuple[tuple[Variant, Sequence[str], str], ...] = (
        ("baseline", baseline_argv, baseline_digest),
        ("candidate", candidate_argv, candidate_digest),
    )
    jobs: list[_Job] = []
    for variant, argv, runner_digest in variants:
        for case in cases:
            case_digest = vault.case_digest(case)
            if not vault.verify_digest(case, case_digest):
                raise ContractError("case digest verification failed")
            for trial in range(k):
                jobs.append(
                    _Job(
                        case=case,
                        variant=variant,
                        trial=trial,
                        argv=argv,
                        runner_digest=runner_digest,
                        case_digest=case_digest,
                    )
                )
    rows = _run_jobs(
        jobs,
        runner=runner,
        scorer=scorer,
        cache=cache,
        scorer_digest=scorer_digest,
        max_workers=workers,
    )
    rows.sort(key=lambda row: (row.case_id, row.variant, row.trial))
    dataset = PairedDataset(results=tuple(rows))
    return evaluate(
        dataset,
        policy=applied,
        tamper_findings=tamper_findings,
        source=TRUSTED_RUN_SOURCE,
    )


def _run_jobs(
    jobs: Sequence[_Job],
    *,
    runner: AppRunner,
    scorer: Scorer,
    cache: ResultCache,
    scorer_digest: str,
    max_workers: int,
) -> list[CaseResult]:
    if max_workers == 1 or len(jobs) <= 1:
        try:
            return [
                _run_job(
                    job,
                    runner=runner,
                    scorer=scorer,
                    cache=cache,
                    scorer_digest=scorer_digest,
                )
                for job in jobs
            ]
        except ContractError:
            raise
        except Exception as exc:
            raise ContractError("internal error") from exc
    pool = ThreadPoolExecutor(max_workers=max_workers)
    try:
        futures = [
            pool.submit(
                _run_job,
                job,
                runner=runner,
                scorer=scorer,
                cache=cache,
                scorer_digest=scorer_digest,
            )
            for job in jobs
        ]
        indexed: dict[Future[CaseResult], int] = {
            future: index for index, future in enumerate(futures)
        }
        ordered: dict[int, CaseResult] = {}
        try:
            for future in as_completed(futures):
                ordered[indexed[future]] = future.result()
        except BaseException:
            for pending in futures:
                pending.cancel()
            raise
        return [ordered[index] for index in range(len(futures))]
    except ContractError:
        raise
    except Exception as exc:
        raise ContractError("internal error") from exc
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def _run_job(
    job: _Job,
    *,
    runner: AppRunner,
    scorer: Scorer,
    cache: ResultCache,
    scorer_digest: str,
) -> CaseResult:
    cached = cache.get(
        case_digest=job.case_digest,
        runner_digest=job.runner_digest,
        scorer_digest=scorer_digest,
        trial_index=job.trial,
        schema_version=CACHE_SCHEMA_VERSION,
    )
    if cached is not None:
        _require_cached_match(
            cached, case=job.case, variant=job.variant, trial=job.trial
        )
        return cached
    started = time.perf_counter()
    try:
        outcome = runner.invoke(job.argv, job.case.stdin_bytes())
    except ContractError:
        raise
    except Exception as exc:
        raise ContractError("internal error") from exc
    fallback_latency_ms = (time.perf_counter() - started) * 1000
    result = _to_case_result(
        case=job.case,
        variant=job.variant,
        trial=job.trial,
        outcome=outcome,
        scorer=scorer,
        fallback_latency_ms=fallback_latency_ms,
    )
    cache.put(
        case_digest=job.case_digest,
        runner_digest=job.runner_digest,
        scorer_digest=scorer_digest,
        trial_index=job.trial,
        schema_version=CACHE_SCHEMA_VERSION,
        result=result,
    )
    return result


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
    fallback_latency_ms: float,
) -> CaseResult:
    latency_ms = _clean_metric(outcome.latency_ms)
    if latency_ms is None:
        latency_ms = _clean_metric(fallback_latency_ms)
    cost_usd = _clean_metric(outcome.cost_usd)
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
            latency_ms=latency_ms,
            cost_usd=cost_usd,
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
        latency_ms=latency_ms,
        cost_usd=cost_usd,
    )


def _clean_metric(value: float | None) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _infra_code(outcome: InvocationOutcome) -> str | None:
    if outcome.timed_out:
        return INFRA_TIMEOUT
    if outcome.truncated:
        return INFRA_OUTPUT_TRUNCATED
    if outcome.returncode != 0:
        return INFRA_NONZERO_EXIT
    return None
