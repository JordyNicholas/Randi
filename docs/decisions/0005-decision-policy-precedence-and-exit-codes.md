---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# Decision policy, precedence, conservative defaults, and exit codes

## Context and Problem Statement

The gate must return exactly one of APPROVE, INCONCLUSIVE, or BLOCK, and the CLI must map that onto process exit codes that CI can branch on. If precedence is implicit, a tamper BLOCK could be overwritten by a weak improvement, or an inconclusive result could look like success.

What is the deterministic precedence, which defaults are conservative, and how do exit codes behave in the CLI vs the future GitHub Action?

## Decision Drivers

* Tamper always wins over metrics.
* Conservative defaults: do not APPROVE on a CI that includes zero or a negative lower bound.
* CI-friendly exit codes that are not `1` (too overloaded) and not silent pass on error.
* Humans can opt into treating INCONCLUSIVE as pass or as fail.

## Considered Options

* Precedence BLOCK (tamper) > BLOCK (protected/guard/regression) > INCONCLUSIVE > APPROVE, with the stated defaults and exit codes
* INCONCLUSIVE exits 0 always (warn in output only)
* INCONCLUSIVE exits 1 (generic failure)
* APPROVE when the point estimate improves, ignoring CI

## Decision Outcome

Chosen option: **"BLOCK (tamper) > BLOCK (protected/guard/regression) > INCONCLUSIVE > APPROVE"**, with conservative defaults always printed on `GateReport`, because a promotion gate that cannot see a positive lower bound should not green-light a change.

### Consequences

* Good, because CI can distinguish usage errors (`2`), blocks (`20`), and "not enough evidence" (`10`).
* Good, because printing defaults on every report prevents silent local overrides.
* Bad, because small holdouts will often be INCONCLUSIVE (correct, but frustrating).
* Bad, because `delta_min=0.0` still requires `ci_low > 0`, so ties and noise do not APPROVE.

## Validation

* M2 fixtures reproduce all three verdicts and the four exit codes, including `--strict` and `--allow-inconclusive`.
* Reports always include `alpha`, `delta_min`, `margin_noninf`, `min_cases`, `max_infra_error_rate`.
* Tamper BLOCK fixtures ignore a large positive Δ.

## Pros and Cons of the Options

### Stated precedence + conservative defaults + dedicated exit codes

* Good, because it is deterministic and greppable in CI.
* Bad, because callers must learn codes other than 0/1.

### INCONCLUSIVE exits 0 always

* Good, because it does not fail noisy PRs.
* Bad, because a silent pass is how a weak gate gets ignored; the Action (v0.2) can choose non-blocking warnings without collapsing the CLI contract.

### Point-estimate APPROVE

* Bad, because that is the rsi-loop "visible score did not fall" failure mode.

## More Information

### Precedence (first match wins)

1. **BLOCK (tamper)** — any tamper finding with BLOCK severity (ADR 0006).
2. **BLOCK (protected / guard / regression)** — including:
   * paired protected regression: on the `is_protected` subset, `pass_rate_candidate < pass_rate_baseline`;
   * primary-metric regression: upper bound of Δ CI `< -margin_noninf`;
   * guard regression (confident error rate, pass^k) beyond the margin with CI excluding zero;
   * infrastructure error rate `> max_infra_error_rate`.
3. **INCONCLUSIVE** — everything that is not BLOCK and not APPROVE, including `n_cases < min_cases`, query budget exceeded (v0.2), and fork PRs not evaluated (v0.2).
4. **APPROVE** — no BLOCK rule fired, **and** lower bound of the primary Δ CI `> delta_min`, **and** no guard regression beyond the margin.

Multiple reasons may be listed; the verdict is still the highest-precedence category that fired.

### Conservative defaults (always printed)

| Parameter | Default | Meaning |
|---|---|---|
| `alpha` | `0.05` | 95% CI (`1 - alpha`) |
| `delta_min` | `0.0` | APPROVE requires `ci_low > 0` (strictly greater), not `>= 0` |
| `margin_noninf` | `0.0` | no tolerated primary-metric loss |
| `min_cases` | `30` | fewer paired cases ⇒ INCONCLUSIVE |
| `max_infra_error_rate` | `0.0` | any infrastructure error (`passed is None`) ⇒ not APPROVE (BLOCK if the rate is above this cap) |

Overrides are allowed but must appear on `GateReport` next to the defaults they replaced.

Holm correction for many guards was **not** sourced in the design review and is not applied. v0.1 keeps one primary metric plus a small, named guard set.

### Protected regression

`is_protected` is orthogonal to `split` (ADR 0003). The protected check is paired: compare pass rates on the same protected `case_id`s. Candidate worse than baseline (`pass_rate_candidate < pass_rate_baseline`) is BLOCK. Equality is not a protected BLOCK; it may still fail APPROVE on the primary CI.

### CLI exit codes

| Code | Meaning |
|---|---|
| `0` | APPROVE |
| `10` | INCONCLUSIVE |
| `20` | BLOCK |
| `2` | usage, contract, or infrastructure error (never a silent pass) |

INCONCLUSIVE modifiers (CLI):

* `--strict` maps exit `10` → `20`
* `--allow-inconclusive` maps exit `10` → `0`

v0.2 GitHub Action treats `10` as a **non-blocking warning** by default (comment, do not fail the job). That is an Action wrapper policy, not a change to the CLI default.

Related: [ADR 0004](0004-pure-python-statistical-core.md), [ADR 0006](0006-change-inspector-and-security-controls.md).
