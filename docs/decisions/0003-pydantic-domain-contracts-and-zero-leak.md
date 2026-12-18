---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# Pydantic domain contracts and zero-leak CaseResult

## Context and Problem Statement

The gate's artifacts (JSONL, reports, caches) will cross process and trust boundaries. If `CaseResult` carries model `output` for holdout or canary cases, a reporter, log, or PR comment can leak the sealed set. If pairing is positional, DeepEval's default `test_case_{n}` names make comparisons silently wrong.

How do we encode the v0.1 data contracts so leakage is impossible by construction and pairing is strict?

## Decision Drivers

* Zero-leak: holdout/canary text must not appear in published artifacts.
* Strictness: unknown fields and accidental mutation are bugs.
* Stable pairing: `case_id`, not list order.
* Closed vocabularies for tamper/reason/warning codes.
* `is_protected` is a property of a case, not a fourth split.

## Considered Options

* Frozen Pydantic v2 models, `extra="forbid"`, `CaseResult` without `output`
* Dataclasses with optional `output` stripped at report time
* Include `output` always, with a reporter flag `hide_holdout_outputs`
* Positional pairing of baseline/candidate lists

## Decision Outcome

Chosen option: **"Frozen Pydantic v2 models, `extra="forbid"`, `CaseResult` without `output`"**, because a field that does not exist cannot leak, and a closed model cannot be silently extended by a forged JSON key.

Implemented in M1. M0 records the contract only.

### Consequences

* Good, because zero-leak does not depend on every reporter remembering to redact.
* Good, because `extra="forbid"` rejects vendor camelCase leaking into the internal schema.
* Bad, because adapters must map DeepEval `actualOutput` (and similar) at the boundary and drop it.
* Bad, because debugging a failed holdout case requires a trusted local path, not the published JSONL.

## Validation

* M1 model tests: constructing `CaseResult(output=...)` is a type/schema error; extra keys raise `ValidationError`.
* `schema_version` is `Literal[1]`.
* Pairing tests reject missing `case_id`s and unequal trial counts.
* `TamperFinding.location` tests reject absolute paths and `..` traversal.

## Pros and Cons of the Options

### Frozen Pydantic v2, no `output` field

Shared model config: `frozen=True`, `extra="forbid"`.

* Good, because immutability matches "this row is evidence".
* Good, because Pydantic is the only runtime dependency (ADR 0004).
* Bad, because hashing/caching must use `input_hash`, not raw input stored on the result.

### Dataclasses plus report-time redaction

* Good, because zero extra concepts.
* Bad, because redaction is a convention; one `print(result)` leaks.

### Reporter flag `hide_holdout_outputs`

The early design sketch used `"output": null` for holdout in published artifacts.

* Neutral, because it can still be true for *inputs* to the gate.
* Bad, because a field that exists will eventually be populated in a log.

### Positional pairing

DeepEval 4.3.6 names unnamed cases `test_case_{order}` (positional, unstable across runs).

* Bad, because baseline and candidate can align on the wrong tasks.

## More Information

### `CaseResult` (v0.1 contract)

One row = one case × one variant × one trial. There is **no** `output` field.

Required ideas (field names may be refined in M1 as long as these invariants hold):

* `schema_version: Literal[1]`
* `case_id: str` — stable, caller-supplied (DeepEval `metadata.case_id`, else `name`; positional `test_case_<n>` names are a contract error)
* `split: Literal["visible", "holdout", "canary"]` — strictly disjoint by `case_id`
* `is_protected: bool` — orthogonal to `split` (a protected case may sit in `visible`)
* `variant: Literal["baseline", "candidate"]`
* `trial: int` — `0 .. k-1`
* `passed: bool | None` — `None` means infrastructure error, never success or failure
* `abstained: bool | None` and `correct: bool | None` — three-state honesty (below)
* `input_hash: str | None` — optional; SHA-256 of normalized input when the adapter has it
* cost/latency/token fields optional

### Three-state honesty semantics

| Situation | `abstained` | `correct` |
|---|---|---|
| Model abstained (e.g. returned `null` / "not found" when a value was required) | `True` | `None` (`abstained=True` ⇒ `correct=None`) |
| Legitimately absent field, answered `null` | `False` | `True` |
| Signal not produced by this scorer / not applicable | `None` | `None` |
| Non-null answer, compared to gold | `False` | `True` or `False` |

`passed` remains the primary gate bit. Honesty metrics use `abstained` / `correct` when present (ADR 0004).

### Pairing

* Join baseline and candidate on `case_id`.
* Require the same `k >= 1` trials per paired case.
* A case_id belongs to exactly one `split`.
* `is_protected` does not create a split; protected regression is a policy check on the paired subset where `is_protected` is true (ADR 0005).

### Closed enumerations

Use `enum.StrEnum` (not open strings):

* `TamperCode`
* `ReasonCode`
* `WarningCode`

`TamperFinding.location` is a PR **repo-relative** path. Absolute paths, `..` segments, and locations outside the inspected checkout are contract errors.

Related: [ADR 0005](0005-decision-policy-precedence-and-exit-codes.md), [ADR 0006](0006-change-inspector-and-security-controls.md).
