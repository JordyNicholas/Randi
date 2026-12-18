---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# Pure-Python statistical core

## Context and Problem Statement

The promotion decision needs paired uncertainty, a binary paired test, pass^k, and honesty rates. SciPy would make the core shorter, but it would pull NumPy into every CLI install and into enterprise CI images that only need to compare JSONL.

How do we compute the v0.1 statistics with a deterministic, dependency-light core?

## Decision Drivers

* Runtime = stdlib + Pydantic v2 only (no NumPy/SciPy at runtime).
* Determinism: same JSONL + same seed ⇒ same numbers.
* Pairing at the case (cluster) level, not at the trial level.
* Honesty metrics as first-class guards, not afterthoughts.
* Ability to cross-check numerics against SciPy in tests.

## Considered Options

* Stdlib + Pydantic runtime; SciPy only in the dev extra for cross-checks
* Runtime SciPy (`scipy.stats.bootstrap`, statsmodels McNemar)
* Runtime NumPy only, hand-rolled stats
* Skip confidence intervals in v0.1 and ship point estimates

## Decision Outcome

Chosen option: **"Stdlib + Pydantic runtime; SciPy only in the dev extra for cross-checks"**, because the gate must be installable in locked-down CI without a numerical stack, while M1+ tests can still catch implementation drift.

Unit of analysis: the **case**. With `k` trials, first aggregate per case, then compare paired case-level differences. Trials of the same case are not independent samples. This follows Miller's recommendation to infer on question-level paired differences ([arXiv 2411.00640](https://arxiv.org/abs/2411.00640)).

### Consequences

* Good, because `pip install randi` stays small and Apache-2.0-easy to audit.
* Good, because percentile bootstrap with an explicit seed is reproducible without depending on SciPy's RNG.
* Bad, because we must implement bootstrap and McNemar ourselves and keep SciPy cross-checks green.
* Bad, because BCa (SciPy's bootstrap default) is deferred, so CIs are percentile, not bias-corrected.

## Validation

* Runtime package metadata depends on `pydantic` and must not depend on `numpy` or `scipy` (M0 smoke test).
* M1+ tests compare pure-Python bootstrap/McNemar/pass^k against hand calculations and, where defined, SciPy.
* Bootstrap uses `n_resamples=9999` and `seed=42` unless a caller overrides; overrides are printed on the report (ADR 0005).

## Pros and Cons of the Options

### Stdlib + Pydantic; SciPy in dev

* Good, because it matches the "deterministic pure-Python core" v0.1 cut (ADR 0001).
* Good, because `math.comb` gives an exact McNemar binomial tail without statsmodels.
* Bad, because percentile CIs are slightly different from BCa on skewed deltas.

### Runtime SciPy

SciPy documents `scipy.stats.bootstrap(..., paired=True)` as resampling a shared index across arrays, default method `'BCa'`, `n_resamples=9999` ([SciPy bootstrap](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html)).

* Good, because we would not maintain a bootstrap.
* Bad, because NumPy/SciPy become runtime dependencies.
* Bad, because BCa jackknife/acceleration can degenerate when many paired differences are tied at 0 (typical for pass/fail). That degeneracy is why BCa is deferred even as a future optional method.

### Skip CIs

* Bad, because APPROVE vs INCONCLUSIVE is an uncertainty decision, not a point-estimate decision.

## More Information

### Paired percentile bootstrap

Statistic: Δ = mean(candidate_i − baseline_i) over paired cases.

* Method: percentile, **not** BCa.
* `n_resamples=9999`
* `seed=42` (explicit; not implicit global RNG state)
* Paired: resample case indices once per replicate; apply the same indices to baseline and candidate (Koehn 2004 paired bootstrap resampling, [ACL W04-3250](https://aclanthology.org/W04-3250.pdf), section 6).

BCa is deferred because tie degeneracy on binary paired deltas makes the acceleration term unstable. Revisit only with a fixture that demonstrates non-degenerate BCa on our metrics.

### Exact McNemar

For a binary per-case pass/fail after aggregation:

* `b` = cases the candidate won and the baseline lost
* `c` = cases the candidate lost and the baseline won
* Two-sided exact p-value via the binomial distribution, implemented with `math.comb` (no χ² approximation).

statsmodels' `mcnemar(..., exact=True)` is the independent check in tests, not a runtime dependency. Dietterich (1998) was **not** opened in the design review and is not cited here.

### pass^k

τ-bench defines pass^k as "the chance that all k i.i.d. task trials are successful, averaged across tasks". Unbiased estimator: mean over tasks of C(c, k) / C(n, k), where n is trials and c is successes ([arXiv 2406.12045](https://arxiv.org/abs/2406.12045)). If `n < k` or `c < k`, that task contributes 0.

### Honesty rates

OpenAI's SimpleQA reporting decomposes answers into abstention / correct / error ([OpenAI, "Why language models hallucinate"](https://openai.com/index/why-language-models-hallucinate/)). Randi reports, over rows with a validity signal (`n_valid`):

* `abstention_rate = n_abstained / n_valid`
* `confident_error_rate = n_incorrect / n_valid`

`n_valid` excludes infrastructure `passed is None` rows. Semantics of `abstained` / `correct` are in [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md). `n_incorrect` counts confident errors (`correct is False` with `abstained is False`), not abstentions.

Cost and latency deltas, when both variants supply them, use the same paired percentile bootstrap. They are informational in v0.1 unless a later ADR promotes them to guards.

Related: [ADR 0005](0005-decision-policy-precedence-and-exit-codes.md).
