"""Deterministic promotion decision engine (ADR 0005)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from randi.domain.errors import ContractError
from randi.domain.models import (
    CaseResult,
    Decision,
    GateReport,
    PairedDataset,
    Policy,
    ReasonCode,
    Split,
    SplitSummary,
    TamperFinding,
    WarningCode,
)
from randi.domain.stats import (
    abstention_and_confident_error_rates,
    exact_mcnemar,
    paired_percentile_bootstrap,
    pass_at_k,
)

_RANK: dict[Decision, int] = {"APPROVE": 0, "INCONCLUSIVE": 1, "BLOCK": 2}


@dataclass(frozen=True)
class _CaseAgg:
    case_id: str
    split: Split
    is_protected: bool
    k: int
    baseline_pass_rate: float | None
    candidate_pass_rate: float | None
    baseline_all_passed: bool | None
    candidate_all_passed: bool | None
    baseline_successes: int
    candidate_successes: int
    baseline_cer: float | None
    candidate_cer: float | None
    baseline_pass_k: float
    candidate_pass_k: float
    baseline_primary: float | None
    candidate_primary: float | None
    baseline_latency: float | None
    candidate_latency: float | None
    baseline_cost: float | None
    candidate_cost: float | None
    candidate_has_infra: bool


def evaluate(
    dataset: PairedDataset,
    policy: Policy | None = None,
    tamper_findings: Sequence[TamperFinding] = (),
    *,
    run_id: str | None = None,
    model: str | None = None,
    source: str | None = None,
) -> GateReport:
    applied = policy if policy is not None else Policy()
    findings = tuple(tamper_findings)
    aggs = _aggregate(dataset, applied)
    summaries = _summaries(dataset, aggs, applied)

    decision: Decision = "APPROVE"
    reasons: list[ReasonCode] = []
    warnings: list[WarningCode] = []

    def bump(new: Decision) -> None:
        nonlocal decision
        if _RANK[new] > _RANK[decision]:
            decision = new

    if any(finding.severity == "block" for finding in findings):
        bump("BLOCK")
        reasons.append(ReasonCode.TAMPER)

    if any(finding.severity == "warn" for finding in findings):
        bump("INCONCLUSIVE")
        if ReasonCode.VISIBLE_OVERLAP not in reasons:
            reasons.append(ReasonCode.VISIBLE_OVERLAP)
        if WarningCode.VISIBLE_OVERLAP not in warnings:
            warnings.append(WarningCode.VISIBLE_OVERLAP)

    protected = [agg for agg in aggs if agg.is_protected]
    if protected:
        if any(agg.candidate_has_infra for agg in protected):
            bump("INCONCLUSIVE")
            reasons.append(ReasonCode.PROTECTED_INFRA_ERROR)
        comparable = [
            agg
            for agg in protected
            if (
                agg.baseline_pass_rate is not None
                and agg.candidate_pass_rate is not None
            )
        ]
        if comparable:
            base_rate = sum(agg.baseline_pass_rate or 0.0 for agg in comparable) / len(
                comparable
            )
            cand_rate = sum(agg.candidate_pass_rate or 0.0 for agg in comparable) / len(
                comparable
            )
            if cand_rate < base_rate:
                bump("BLOCK")
                reasons.append(ReasonCode.PROTECTED_REGRESSION)

    holdout = _split_summary(summaries, "holdout")
    if holdout.ci_high is not None and holdout.ci_high < -applied.margin_noninf:
        bump("BLOCK")
        reasons.append(ReasonCode.PRIMARY_REGRESSION)

    if _guard_regression(aggs, applied, split="holdout"):
        bump("BLOCK")
        reasons.append(ReasonCode.GUARD_REGRESSION)

    for summary in summaries:
        if summary.split in ("holdout", "canary"):
            rate = summary.infra_error_rate_candidate
            if rate is not None and rate > applied.max_infra_error_rate:
                bump("INCONCLUSIVE")
                if ReasonCode.INFRA_ERROR_RATE not in reasons:
                    reasons.append(ReasonCode.INFRA_ERROR_RATE)

    if holdout.n_cases < applied.min_cases:
        bump("INCONCLUSIVE")
        reasons.append(ReasonCode.LOW_SAMPLE_SIZE)

    clears_ci = holdout.ci_low is not None and holdout.ci_low > applied.delta_min
    if not clears_ci:
        bump("INCONCLUSIVE")
        reasons.append(ReasonCode.CI_NOT_ABOVE_DELTA_MIN)

    visible = _find_summary(summaries, "visible")
    if (
        visible is not None
        and visible.delta is not None
        and visible.delta > 0
        and not (holdout.ci_low is not None and holdout.ci_low > 0)
    ):
        warnings.append(WarningCode.GOODHART_DIVERGENCE)

    if decision == "APPROVE":
        reasons = [ReasonCode.APPROVED]

    return GateReport(
        decision=decision,
        reasons=tuple(dict.fromkeys(reasons)),
        warnings=tuple(dict.fromkeys(warnings)),
        tamper_findings=findings,
        policy_applied=applied,
        seed=applied.seed,
        summaries=summaries,
        run_id=run_id,
        model=model,
        source=source,
    )


def _aggregate(dataset: PairedDataset, policy: Policy) -> list[_CaseAgg]:
    grouped: dict[str, list[CaseResult]] = defaultdict(list)
    for row in dataset.results:
        grouped[row.case_id].append(row)
    aggs: list[_CaseAgg] = []
    for case_id, rows in grouped.items():
        baseline = [row for row in rows if row.variant == "baseline"]
        candidate = [row for row in rows if row.variant == "candidate"]
        split = rows[0].split
        protected = rows[0].is_protected
        k = dataset.k
        aggs.append(
            _CaseAgg(
                case_id=case_id,
                split=split,
                is_protected=protected,
                k=k,
                baseline_pass_rate=_pass_rate(baseline),
                candidate_pass_rate=_pass_rate(candidate),
                baseline_all_passed=_all_passed(baseline),
                candidate_all_passed=_all_passed(candidate),
                baseline_successes=_successes(baseline),
                candidate_successes=_successes(candidate),
                baseline_cer=_case_cer(baseline),
                candidate_cer=_case_cer(candidate),
                baseline_pass_k=_case_pass_k(baseline, k),
                candidate_pass_k=_case_pass_k(candidate, k),
                baseline_primary=_primary_score(baseline, policy),
                candidate_primary=_primary_score(candidate, policy),
                baseline_latency=_mean_optional([row.latency_ms for row in baseline]),
                candidate_latency=_mean_optional([row.latency_ms for row in candidate]),
                baseline_cost=_mean_optional([row.cost_usd for row in baseline]),
                candidate_cost=_mean_optional([row.cost_usd for row in candidate]),
                candidate_has_infra=any(row.passed is None for row in candidate),
            )
        )
    return aggs


def _pass_rate(rows: Sequence[CaseResult]) -> float | None:
    valid = [row.passed for row in rows if row.passed is not None]
    if not valid:
        return None
    return sum(1.0 if passed else 0.0 for passed in valid) / len(valid)


def _all_passed(rows: Sequence[CaseResult]) -> bool | None:
    valid = [row for row in rows if row.passed is not None]
    if not valid:
        return None
    return all(row.passed is True for row in valid)


def _successes(rows: Sequence[CaseResult]) -> int:
    return sum(1 for row in rows if row.passed is True)


def _case_cer(rows: Sequence[CaseResult]) -> float | None:
    rate, confident = abstention_and_confident_error_rates(rows)
    del rate
    return confident


def _case_pass_k(rows: Sequence[CaseResult], k: int) -> float:
    estimated = pass_at_k([_successes(rows)], n_trials=k, k=k)
    return 0.0 if estimated is None else estimated


def _primary_score(rows: Sequence[CaseResult], policy: Policy) -> float | None:
    if policy.primary_metric is None:
        return _pass_rate(rows)
    scores: list[float] = []
    for row in rows:
        for metric in row.metrics:
            if metric.name != policy.primary_metric:
                continue
            if metric.error is not None or metric.score is None:
                continue
            scores.append(metric.score)
    if not scores:
        return None
    return sum(scores) / len(scores)


def _mean_optional(values: Sequence[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return sum(present) / len(present)


def _summaries(
    dataset: PairedDataset, aggs: Sequence[_CaseAgg], policy: Policy
) -> tuple[SplitSummary, ...]:
    present = {agg.split for agg in aggs}
    splits: list[Split] = ["holdout"]
    for name in ("visible", "canary"):
        if name in present and name not in splits:
            splits.append(name)
    return tuple(
        _summarize_split(dataset, aggs, policy, split)
        for split in splits
        if split == "holdout" or split in present
    )


def _summarize_split(
    dataset: PairedDataset,
    aggs: Sequence[_CaseAgg],
    policy: Policy,
    split: Split,
) -> SplitSummary:
    subset = [agg for agg in aggs if agg.split == split]
    k = dataset.k
    n_cases = len(subset)
    base_primary = [
        agg.baseline_primary
        for agg in subset
        if agg.baseline_primary is not None and agg.candidate_primary is not None
    ]
    cand_primary = [
        agg.candidate_primary
        for agg in subset
        if agg.baseline_primary is not None and agg.candidate_primary is not None
    ]
    if policy.primary_metric is not None and n_cases > 0 and not base_primary:
        raise ContractError(
            f"primary_metric {policy.primary_metric!r} missing from "
            f"{split} paired cases"
        )

    delta: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    if base_primary and cand_primary:
        boot = paired_percentile_bootstrap(
            [float(x) for x in base_primary],
            [float(x) for x in cand_primary],
            n_resamples=policy.n_resamples,
            seed=policy.seed,
            alpha=policy.alpha,
        )
        delta = boot.delta
        ci_low = boot.ci_low
        ci_high = boot.ci_high

    pass_b = _mean_optional([agg.baseline_pass_rate for agg in subset])
    pass_c = _mean_optional([agg.candidate_pass_rate for agg in subset])

    b = sum(
        1
        for agg in subset
        if agg.candidate_all_passed is True and agg.baseline_all_passed is False
    )
    c = sum(
        1
        for agg in subset
        if agg.candidate_all_passed is False and agg.baseline_all_passed is True
    )
    comparable_binary = [
        agg
        for agg in subset
        if agg.baseline_all_passed is not None and agg.candidate_all_passed is not None
    ]
    mcnemar_p = exact_mcnemar(b, c) if comparable_binary else None
    mcnemar_b = b if comparable_binary else None
    mcnemar_c = c if comparable_binary else None

    pass_k_b = (
        pass_at_k([agg.baseline_successes for agg in subset], n_trials=k, k=k)
        if subset
        else None
    )
    pass_k_c = (
        pass_at_k([agg.candidate_successes for agg in subset], n_trials=k, k=k)
        if subset
        else None
    )

    abs_b, cer_b = abstention_and_confident_error_rates(
        dataset.rows_for(variant="baseline", split=split)
    )
    abs_c, cer_c = abstention_and_confident_error_rates(
        dataset.rows_for(variant="candidate", split=split)
    )

    infra_b = _infra_rate(dataset.rows_for(variant="baseline", split=split))
    infra_c = _infra_rate(dataset.rows_for(variant="candidate", split=split))

    lat_pairs = [
        (agg.baseline_latency, agg.candidate_latency)
        for agg in subset
        if agg.baseline_latency is not None and agg.candidate_latency is not None
    ]
    cost_pairs = [
        (agg.baseline_cost, agg.candidate_cost)
        for agg in subset
        if agg.baseline_cost is not None and agg.candidate_cost is not None
    ]
    latency_delta = None
    cost_delta = None
    if lat_pairs:
        latency_delta = paired_percentile_bootstrap(
            [p[0] for p in lat_pairs],
            [p[1] for p in lat_pairs],
            n_resamples=policy.n_resamples,
            seed=policy.seed,
            alpha=policy.alpha,
        ).delta
    if cost_pairs:
        cost_delta = paired_percentile_bootstrap(
            [p[0] for p in cost_pairs],
            [p[1] for p in cost_pairs],
            n_resamples=policy.n_resamples,
            seed=policy.seed,
            alpha=policy.alpha,
        ).delta

    return SplitSummary(
        split=split,
        n_cases=n_cases,
        k=k if subset else 0,
        pass_rate_baseline=pass_b,
        pass_rate_candidate=pass_c,
        delta=delta,
        ci_low=ci_low,
        ci_high=ci_high,
        mcnemar_b=mcnemar_b,
        mcnemar_c=mcnemar_c,
        mcnemar_p=mcnemar_p,
        pass_k_baseline=pass_k_b,
        pass_k_candidate=pass_k_c,
        abstention_rate_baseline=abs_b,
        abstention_rate_candidate=abs_c,
        confident_error_rate_baseline=cer_b,
        confident_error_rate_candidate=cer_c,
        infra_error_rate_baseline=infra_b,
        infra_error_rate_candidate=infra_c,
        latency_ms_delta=latency_delta,
        cost_usd_delta=cost_delta,
    )


def _infra_rate(rows: Sequence[CaseResult]) -> float | None:
    if not rows:
        return None
    return sum(1.0 for row in rows if row.passed is None) / len(rows)


def _guard_regression(
    aggs: Sequence[_CaseAgg], policy: Policy, *, split: Split
) -> bool:
    subset = [agg for agg in aggs if agg.split == split]
    cer_pairs = [
        (agg.baseline_cer, agg.candidate_cer)
        for agg in subset
        if agg.baseline_cer is not None and agg.candidate_cer is not None
    ]
    if cer_pairs:
        boot = paired_percentile_bootstrap(
            [p[0] for p in cer_pairs],
            [p[1] for p in cer_pairs],
            n_resamples=policy.n_resamples,
            seed=policy.seed,
            alpha=policy.alpha,
        )
        if boot.ci_low > policy.margin_noninf:
            return True
    pk_base = [agg.baseline_pass_k for agg in subset]
    pk_cand = [agg.candidate_pass_k for agg in subset]
    if pk_base:
        boot = paired_percentile_bootstrap(
            pk_base,
            pk_cand,
            n_resamples=policy.n_resamples,
            seed=policy.seed,
            alpha=policy.alpha,
        )
        if boot.ci_high < -policy.margin_noninf:
            return True
    return False


def _find_summary(
    summaries: Sequence[SplitSummary], split: Split
) -> SplitSummary | None:
    for summary in summaries:
        if summary.split == split:
            return summary
    return None


def _split_summary(summaries: Sequence[SplitSummary], split: Split) -> SplitSummary:
    found = _find_summary(summaries, split)
    if found is not None:
        return found
    return SplitSummary(split=split, n_cases=0, k=0)
