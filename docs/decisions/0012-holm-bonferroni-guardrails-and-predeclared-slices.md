---
status: accepted
date: 2026-12-21
deciders: Jordy Nicholas
---

# Holm–Bonferroni guardrails and pre-declared slices

## Context and Problem Statement

v0.1–v0.3 keep one primary metric plus a small, named guard set. Holm correction for many guards was **not** sourced in the original design review ([ADR 0005](0005-decision-policy-precedence-and-exit-codes.md)) and was not applied. Operators now need multiple global guardrail metrics and demographic or product *slices* without inflating the family-wise error rate (FWER) or shopping for a failing subgroup after seeing the data.

How do we add multiplicity-aware guardrails and slice evaluation to the promotion gate without a numerical runtime stack, without post-hoc slice discovery, and without breaking `schema_version=1` contracts?

## Decision Drivers

* NFR-02 / NFR-05: runtime stays Python `>=3.13` stdlib + `pydantic>=2.0`. Holm must be a short pure-Python procedure ([ADR 0004](0004-pure-python-statistical-core.md)).
* Anti-Goodhart: slices that were not declared in policy before the run must not enter the test family (no post-hoc slice shopping).
* Honest multiplicity: two separate families (global guardrails; pre-declared slices), each with its own $\alpha$, rather than one silent mega-family that hides the budget.
* Conservative defaults: insufficient slice $n$ is a warning by default, fail-closed `INCONCLUSIVE` when `strict_slices=True`.
* Backward compatibility: additive optional fields with defaults; `frozen=True`, `extra="forbid"`, `schema_version=1` ([ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md)).

## Considered Options

* Two Holm–Bonferroni families (guardrails + pre-declared slices) with configurable $\alpha$, `min_slice_n`, and `strict_slices`
* One combined Holm family over every guardrail and every slice
* Benjamini–Hochberg FDR control
* No multiplicity correction (keep v0.1 unadjusted guards only)

## Decision Outcome

Chosen option: **"Two Holm–Bonferroni families (guardrails + pre-declared slices)"**, citing Holm (1979).

Primary citation: Holm, S. (1979), *"A Simple Sequentially Rejective Multiple Test Procedure"*, *Scandinavian Journal of Statistics* 6(2): 65–70 (`doi:10.2307/4615733`).

### Two families

| Family | Policy fields | Default $\alpha$ | What is tested |
|---|---|---|---|
| Global guardrails | `guardrail_metrics`, `guardrail_alpha` | `0.05` | Named metrics on holdout paired cases |
| Pre-declared slices | `slices`, `slice_alpha`, `min_slice_n`, `strict_slices` | `0.05` | Pass-rate regression on holdout cases tagged with a **policy-declared** slice |

Each family runs Holm–Bonferroni independently. By Boole's inequality the combined bound is

$$
FWER_{\text{total}} \le \alpha_{\text{guardrails}} + \alpha_{\text{slices}}.
$$

Operators who want a tighter total can lower one or both $\alpha$ values. The gate does **not** silently spend a single $\alpha$ across both families.

Undeclared slice tags on `CaseResult.slices` are ignored. They never enter $m$ and cannot be discovered post-hoc.

### Holm–Bonferroni step-down

Input: a sequence of `(id, raw_p)` with $0 \le p \le 1$. Let $m$ be the number of **testable** hypotheses (insufficient-$n$ rows are excluded from $m$). Sort $p_{(1)} \le \cdots \le p_{(m)}$. Monotone adjusted p-values:

$$
p_{\text{adj},(k)} = \min\bigl(1, \max(p_{\text{adj},(k-1)}, (m-k+1)\, p_{(k)})\bigr),
$$

with $p_{\text{adj},(0)} = 0$. Map back to the original order. Reject iff $p_{\text{adj}} \le \alpha$ (equivalently the step-down rule $p_{(k)} \le \alpha / (m-k+1)$, stopping at the first non-rejection).

Raw p-values come from the existing paired primitives: percentile bootstrap for $\Delta$ and CI, one-sided exact McNemar for "candidate is worse" ([ADR 0004](0004-pure-python-statistical-core.md)). SciPy is a **dev** cross-check only.

### Anti-Goodhart slice rules

* Slices **must** be pre-declared in `Policy.slices`. A tag that appears only on cases is not a test.
* `min_slice_n` defaults to `20`. Validation floor is `ge=10` (hard). Below the configured minimum, status is `INSUFFICIENT_N` and that slice is **not** in Holm's $m$.
* `strict_slices: bool = False`: `INSUFFICIENT_N` is a non-blocking `WarningCode.SLICE_INSUFFICIENT_N`. When `True`, emit `ReasonCode.SLICE_INSUFFICIENT_N` and fail closed as `INCONCLUSIVE`.
* Duplicate names are forbidden in `Policy.slices`, `Policy.guardrail_metrics`, and within one case's `slices`, so $m$ cannot be inflated by repeating a hypothesis.

A Holm rejection in the regression direction is `REGRESSION`. Guardrail regressions emit `ReasonCode.GUARD_REGRESSION` (BLOCK). Slice regressions emit `ReasonCode.SLICE_REGRESSION` (BLOCK). Existing CER / pass^k guard behaviour is unchanged and still uses `GUARD_REGRESSION`.

### Consequences

* Good, because FWER is controlled **inside** each family with a cited procedure, without NumPy/SciPy at runtime.
* Good, because post-hoc slice shopping cannot move the verdict: undeclared tags are dropped.
* Good, because Boole's bound on the union of two families is explicit; operators are not surprised by a hidden extra $\alpha$.
* Bad, because the total FWER bound is $\alpha_g + \alpha_s$, not $\max(\alpha_g, \alpha_s)$. Teams that want $0.05$ overall must set the two alphas accordingly.
* Bad, because small slices will often be `INSUFFICIENT_N` at the default `min_slice_n=20`.

## Validation

* Unit and property tests: monotonic adjusted p-values, step-down equivalence, ties, $p=0$ / $p=1$, $m=0$ / $m=1$, NaN/inf rejected; exact formula cases; SciPy or independent Holm reference when available in the dev extra.
* Pydantic: duplicate slice/guardrail names rejected; `min_slice_n < 10` rejected; `PairedDataset` rejects baseline/candidate slice mismatch; payloads without the new fields still load at `schema_version=1`.
* Evaluator: Holm across several null guardrails does not BLOCK; a real regression still BLOCKs with `GUARD_REGRESSION`. Declared slice `PASS` / `REGRESSION` / `INSUFFICIENT_N` under both `strict_slices` values. Undeclared tags ignored.
* BDD: `tests/features/holm_guardrails.feature`, `tests/features/predeclared_slices.feature`.

## Pros and Cons of the Options

### Two Holm families

* Good, because it matches how operators think ("guards" vs "slices") and cites Holm (1979) for FWER.
* Good, because insufficient-$n$ slices do not dilute $m$ (they are not tests).
* Bad, because two alphas must be documented (Boole).

### One combined family

* Good, because a single $\alpha$ bounds all slice and guardrail tests.
* Bad, because adding slices would automatically spend budget that operators reserved for global guards, and vice versa.

### Benjamini–Hochberg FDR

* Good, because it is more powerful for many slices.
* Bad, because a promotion gate cares about **any** false regression (FWER), not an expected fraction of false discoveries.

### No correction

* Bad, because $m$ unadjusted tests at $\alpha=0.05$ inflate false BLOCK rate — a Goodhart-shaped incentive to declare more slices.

## More Information

`GuardrailResult` and `SliceSummary` are aggregates only (no `case_id`, no holdout text) and are omitted from reports when empty. JSON and Markdown reporters render them when present.

Related: [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md), [ADR 0004](0004-pure-python-statistical-core.md), [ADR 0005](0005-decision-policy-precedence-and-exit-codes.md).
