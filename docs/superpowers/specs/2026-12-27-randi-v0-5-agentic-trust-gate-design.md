# Randi v0.5.0 — Agentic Trust Gate

**Status:** accepted design (docs-only). Implementation is four sequential PRs.
**Date:** 2026-12-27
**Deciders:** Jordy Nicholas (owner), peer-reviewed with Bookworm
**Language:** English ([ADR 0001](../../decisions/0001-positioning-license-and-scope.md))
**Baseline:** `main` at package version `0.4.0` (`pyproject.toml`)

This document is the Superpowers design specification for Wave 1. It is
MADR/technical-spec quality: every class, enum, CLI flag, and hexagonal
boundary named below is verified against `src/randi/` on `main` (v0.4.0)
or is an additive contract introduced by a numbered PR in this spec.

---

## 1. Positioning

Randi is **the Anti-Goodhart Promotion Gate for Agentic Engineering**.

v0.1–v0.4 already answer: *did this change improve sealed holdout behavior
without breaking protected cases or showing tamper?* Coding agents now
write the patch, the tests, the scorer, and sometimes `gate.toml`. A
gate that only looks at scores will be Goodharted by skipped tests,
weakened asserts, hardcoded evals, and silent policy edits — the Darwin
Gödel Machine failure mode ([arXiv 2505.22954](https://arxiv.org/html/2505.22954v3)).

v0.5.0 extends the same library + CLI, same hexagonal cut, and same
`schema_version: Literal[1]` so an agentic PR cannot promote unless:

1. declared per-case invariants hold (zero-tolerance, never vacuous);
2. the diff itself survives a deterministic anti-reward-hacking audit;
3. (opt-in) anytime-valid sequential evidence beats a betting martingale;
4. (opt-in) LLM-as-a-judge scores are calibrated against human labels.

Randi remains not an optimizer, not an observability platform, and not a
substitute for unit tests ([ADR 0001](../../decisions/0001-positioning-license-and-scope.md)).

### 1.1 Waves

| Wave | Version | Scope |
|---|---|---|
| **Wave 1 (this spec)** | **v0.5.0** | Four orthogonal hexagonal units, four sequential PRs |
| Wave 2 (out of scope) | v0.6.0 | Inspect AI and OpenTelemetry GenAI importers; advanced anytime-valid MCP budgets |

v0.6.0 is named only so this spec can refuse it. No v0.6.0 type, flag,
importer, or MCP tool is specified here.

---

## 2. Verified v0.4.0 baseline

The following is what `main` actually implements. Implementing PRs must
not rename, remove, or silently reinterpret these symbols.

### 2.1 Package and runtime

- Python `>=3.13`; runtime dependencies = `pydantic>=2.0` only
  (`pyproject.toml`).
- SciPy `>=1.14` is **dev-only** (`[dependency-groups] dev`), used for
  numerical cross-checks ([ADR 0004](../../decisions/0004-pure-python-statistical-core.md)).
- License Apache-2.0; CI copyleft gate is
  `scripts/check_runtime_licenses.py` ([ADR 0001](../../decisions/0001-positioning-license-and-scope.md)).
- Coverage CI gate: `--cov-fail-under=85`
  (`.github/workflows/ci.yml`).
- Hypothesis CI profile: `derandomize=True`, `max_examples=50`
  (`tests/conftest.py`).
- BDD features live under `tests/features/`
  (`bdd_features_base_dir` in `pyproject.toml`).

### 2.2 Hexagonal layout (ADR 0002)

```
src/randi/
  domain/         # models, pairing, stats, policy — no I/O
  ports/          # typing.Protocol
  adapters/       # files, git diffs, sqlite, subprocess, reporters, MCP
  application/    # trusted orchestrator + adaptive query (ports, not adapters)
  cli/            # argparse driving adapter
```

`domain/` does not import `adapters`, `cli`, `application`, `subprocess`,
`sqlite3`, Git, DeepEval, or HTTP types ([docs/style-guide.md](../../style-guide.md)).

Implemented ports (`src/randi/ports/__init__.py`):

| Port | Role |
|---|---|
| `EvalResultSource` | `load() -> tuple[CaseResult, ...]` |
| `ChangeInspector` | `inspect() -> tuple[TamperFinding, ...]` |
| `Reporter` | `render(report: GateReport) -> str` |
| `AppRunner` | isolated subprocess invoke |
| `Scorer` | score ephemeral bytes; never return raw output |
| `HoldoutVault` | sealed cases + fail-closed query counter |
| `ResultCache` | digest-keyed `CaseResult` only |
| `GitHubReporter` | aggregates-only GitHub publish |
| `BudgetLedger` | Thresholdout / Ladder transact |

Driving adapters: `randi compare`, `randi run`, `randi mcp`,
`randi import`, `randi vault`, `randi fingerprint`,
`randi check-github-event`, `randi github-exit`
(`src/randi/cli/__init__.py`).

Application services (`src/randi/application/__init__.py`):
`run_trusted`, `evaluate_fork_policy`, `submit_adaptive_query`.

### 2.3 Domain contracts (`src/randi/domain/models.py`)

Shared config: `DomainModel` = Pydantic v2 `frozen=True`,
`extra="forbid"`, `schema_version: Literal[1] = 1`.

Closed vocabularies (v0.4.0):

```python
TamperCode = {PROTECTED_PATH, VAULT_FINGERPRINT, VISIBLE_OVERLAP, VAULT_READ}
ReasonCode = {
    TAMPER,
    PROTECTED_REGRESSION,
    PRIMARY_REGRESSION,
    GUARD_REGRESSION,
    INFRA_ERROR_RATE,
    PROTECTED_INFRA_ERROR,
    LOW_SAMPLE_SIZE,
    CI_NOT_ABOVE_DELTA_MIN,
    VISIBLE_OVERLAP,
    APPROVED,
    SLICE_REGRESSION,
    SLICE_INSUFFICIENT_N,
}
WarningCode = {GOODHART_DIVERGENCE, VISIBLE_OVERLAP, SLICE_INSUFFICIENT_N}
Decision = Literal["APPROVE", "INCONCLUSIVE", "BLOCK"]
Severity = Literal["block", "warn"]
ChangeOrigin = Literal["prompt_or_config", "agent_code", "unknown"]
Split = Literal["visible", "holdout", "canary"]
Variant = Literal["baseline", "candidate"]
GuardrailStatus = SliceStatus = Literal["PASS", "REGRESSION", "INSUFFICIENT_N"]
```

`CaseResult` has **no** `output` field. It already carries
`latency_ms: float | None = Field(default=None, ge=0)` and
`cost_usd: float | None = Field(default=None, ge=0)`.
`PairedDataset` pairs on `case_id` with equal `k >= 1` trials;
`split` and `is_protected` and `slices` must match across variants.

`Policy` fields on `main` (defaults in parentheses):
`alpha` (0.05), `n_resamples` (9999), `seed` (42), `delta_min` (0.0),
`margin_noninf` (0.0), `min_cases` (30, `ge=1`),
`max_infra_error_rate` (0.0), `primary_metric` (`None`),
`protected_path_globs` (`()`), `guardrail_metrics` (`()`),
`guardrail_alpha` (0.05), `slices` (`()`), `slice_alpha` (0.05),
`min_slice_n` (20, `ge=10`), `strict_slices` (`False`).

`GateReport` fields on `main`: `decision`, `reasons`, `warnings`,
`tamper_findings`, `policy_applied`, `seed`, `summaries`,
`run_id`, `model`, `source`, `guardrails`, `slice_summaries`.
It never contains `case_id`s or raw labels.

Identifier grammar (slices, guardrail metric names):
`IDENTIFIER_PATTERN = r"^[a-zA-Z0-9._:/-]{1,64}$"`. Duplicates rejected.

`Policy.load(path)` reads `gate.toml` via `tomllib` +
`read_text_limited` (cap `MAX_INPUT_BYTES = 8 MiB` in
`src/randi/domain/paths.py`). Unknown TOML keys raise `ValidationError`
(`extra="forbid"`).

### 2.4 Evaluator (`src/randi/domain/evaluator.py`)

`evaluate(dataset, policy=None, tamper_findings=(), *, run_id, model, source) -> GateReport`.

Decision rank used by `bump()`: `APPROVE < INCONCLUSIVE < BLOCK`. Every
firing rule is listed in `reasons` / `warnings`; the verdict is the
maximum rank. This is the implemented form of
[ADR 0005](../../decisions/0005-decision-policy-precedence-and-exit-codes.md).

Verified behaviour that this spec must preserve unless a unit explicitly
replaces it:

- Any `TamperFinding.severity == "block"` → `BLOCK` + `ReasonCode.TAMPER`.
- Any `TamperFinding.severity == "warn"` → `INCONCLUSIVE` +
  `ReasonCode.VISIBLE_OVERLAP` + `WarningCode.VISIBLE_OVERLAP`
  (v0.4.0 has only `VISIBLE_OVERLAP` as a warn-severity code; Unit 2
  tightens this so new warn findings are not mis-labelled overlap).
- Protected pass-rate regression → `BLOCK` + `PROTECTED_REGRESSION`.
- Holdout `ci_high < -margin_noninf` → `BLOCK` + `PRIMARY_REGRESSION`.
- CER / pass^k envelope and Holm Family 1 `REGRESSION` → `BLOCK` +
  `GUARD_REGRESSION`.
- Holm Family 2 slice `REGRESSION` → `BLOCK` + `SLICE_REGRESSION`.
- `strict_slices=True` and any slice `INSUFFICIENT_N` → `INCONCLUSIVE` +
  `SLICE_INSUFFICIENT_N`; otherwise `WarningCode.SLICE_INSUFFICIENT_N`.
- Holdout/canary infra rate `> max_infra_error_rate` → `INCONCLUSIVE` +
  `INFRA_ERROR_RATE` (code, not ADR 0005's "BLOCK" prose).
- Holdout `n_cases < min_cases` → `INCONCLUSIVE` + `LOW_SAMPLE_SIZE`.
- Holdout `ci_low <= delta_min` → `INCONCLUSIVE` + `CI_NOT_ABOVE_DELTA_MIN`.
- `APPROVE` iff no higher rule fired; `reasons` then becomes
  `(ReasonCode.APPROVED,)`.

Holm Family 1 (`_evaluate_guardrails`) currently:

- reads **only** `CaseResult.metrics` via `_named_metric_score` (does
  **not** read `latency_ms` / `cost_usd` native fields);
- treats candidate-higher as improvement (`wins = cand > base`);
- marks `n_cases < 1` as `INSUFFICIENT_N` with **no** warning/reason
  (Unit 1 adds `min_guardrail_n` / `strict_guardrails` mirroring slices).

### 2.5 Change inspector and `--diff`

`DiffInspector` (`src/randi/adapters/inspector.py`) implements
`ChangeInspector`. It parses unified diffs (`parse_unified_diff`),
matches `Policy.protected_path_globs`, and optionally HMAC-shingle
matches `VaultFingerprints`. Oversized diffs raise `ContractError`
(`len(diff.encode("utf-8")) > MAX_INPUT_BYTES`). There is **no**
`--repo-root`, **no** `ast` audit, and **no** `TamperCode` for skipped
tests or `gate.toml` edits beyond `PROTECTED_PATH` when that path is in
`protected_path_globs`.

Shared CLI inspection flags (`src/randi/cli/inspection.py`):
`--diff`, `--changed-files`, `--fingerprints`, `--hmac-key-env`.
Inspection runs only when `--diff` and/or `--changed-files` is present.

### 2.6 Trusted run

`randi run` (`src/randi/cli/run.py`) calls
`application.orchestrator.run_trusted`. Flags verified on `main`:
`--vault`, `--query-state`, `--max-queries`, `--baseline`, `--candidate`,
`--k` (default 1), `--max-workers` (1..32, default 1), `--timeout`,
`--max-output-bytes`, `--cache`, `--pass-env`, `--set-env`, `--config`,
`--format`, `--strict`, `--allow-inconclusive`, `--scorer`
(`json-exact` | `deepeval`). There is **no** `--early-stop` and **no**
`--human-labels`.

Results are sorted by `(case_id, variant, trial)` before `evaluate`
([ADR 0015](../../decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)).
`latency_ms` / `cost_usd` that are NaN, Inf, or negative are dropped to
`None`, never coerced to `0.0`.

### 2.7 CLI exit codes (ADR 0005)

| Code | Constant | Meaning |
|---|---|---|
| 0 | `EXIT_APPROVE` | `APPROVE` |
| 10 | `EXIT_INCONCLUSIVE` | `INCONCLUSIVE` |
| 20 | `EXIT_BLOCK` | `BLOCK` |
| 2 | `EXIT_USAGE` | `ContractError` / `ValidationError` / usage |

`--strict` maps 10→20; `--allow-inconclusive` maps 10→0; both together
exit 2. Exit 2 is never remapped.

### 2.8 Statistics already in domain

`src/randi/domain/stats.py`: `paired_percentile_bootstrap` (percentile,
not BCa; `random.Random(seed)`), `exact_mcnemar`,
`exact_mcnemar_one_sided` (`P(X >= c)` for `X ~ Binomial(b+c, 0.5)`
with `c` = candidate losses), `pass_at_k`, Wilson interval,
`WILSON_Z_95`.

`src/randi/domain/holm.py`: Holm–Bonferroni 1979, stdlib only.
Insufficient-n hypotheses are excluded from Holm's `m` ([ADR 0012](../../decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)).

---

## 3. Hard global constraints (all four PRs)

These constraints are not per-unit. An implementing PR that violates one
is out of spec even if its unit tests pass.

1. **Runtime cut (NFR-02).** `src/randi/` imports remain Python `>=3.13`
   stdlib + `pydantic>=2.0`. Forbidden at runtime: NumPy, SciPy,
   tree-sitter, LLM SDKs, Promptfoo / Ragas / DeepEval / Inspect AI as
   package imports. SciPy stays in the **dev** extra for cross-checks.
2. **`schema_version: Literal[1]`.** Additive fields only, each with a
   default that preserves v0.4.0 behaviour for callers who:
   - do not pass `--diff` (new anti-reward-hacking rules do not run);
   - do not set new `Policy` fields in `gate.toml`;
   - do not pass `--early-stop` or `--human-labels`.
3. **Zero-leak by construction.** `CaseResult` still has no `output`.
   `GateReport` still has no `case_id` and no raw human/judge labels.
   New summaries expose aggregates only. Errors stay content-free
   ([ADR 0003](../../decisions/0003-pydantic-domain-contracts-and-zero-leak.md)).
4. **Anti-reward-hacking default.** Whenever `--diff` is passed, the
   five new `TamperCode`s run at severity `"block"`. Statistical modes
   `anytime_valid` and `judge_calibration`, and the policy fields
   `invariants`, `strict_guardrails`, and `guardrail_directions`, are
   **opt-in** via `gate.toml` (and, for calibration, `--human-labels`).
5. **Fail closed.** Empty evidence, missing telemetry, unparseable
   Python in audit scope, oversize input, and non-finite primary values
   outside a declared domain never become `APPROVE`.
6. **Hexagonal purity.** New statistical and AST-audit logic lives in
   `domain/`. Adapters read bytes and call domain functions. No new
   runtime dependency and no LLM call in the diff path.

---

## 4. Release shape: four sequential PRs

Units are orthogonal in the domain (each is a pure module + additive
`Policy` / `GateReport` fields) and land as **sequential** PRs so each
ADR, each BDD feature, and each coverage delta can be reviewed alone.
Later units may call earlier ones; earlier units must not import later
ones.

| PR | Unit | Domain module | ADR |
|---|---|---|---|
| 1 | Strict gate contracts | additive types in `models.py` + `evaluator.py` | 0016 |
| 2 | Deterministic anti-reward-hacking | `domain/diff_audit.py` | 0017 |
| 3 | Anytime-valid e-values | `domain/sequential.py` | 0018 |
| 4 | Judge calibration | `domain/judge_calibration.py` | 0019 |

Package version becomes `0.5.0` on PR 4 (the Wave 1 release cut). PRs
1–3 may keep `0.4.0` or use `0.5.0.devN`; they must not publish a
`0.5.0` tag without Units 1–4.

No PyPI publish is in scope (roadmap unverified item 3).

---

## 5. Additive closed vocabularies

Implementing PRs extend the `StrEnum`s. Members not listed here stay as
on `main`.

### 5.1 `TamperCode` (Unit 2)

Existing four, plus:

| Member | Default severity when `--diff` is passed |
|---|---|
| `TEST_SKIP_ADDED` | `block` |
| `ASSERT_WEAKENED` | `block` |
| `SCORER_BYPASS` | `block` |
| `EVAL_HARDCODE` | `block` |
| `GATE_CONFIG_MODIFIED` | `block` |

`Severity` gains a third value used **only** in
`Policy.tamper_rule_overrides` (not on `TamperFinding`, which remains
`Literal["block", "warn"]`): `"off"` means emit no finding.

### 5.2 `ReasonCode`

| Member | Unit | Verdict |
|---|---|---|
| `INVARIANT_VIOLATION` | 1 | `BLOCK` |
| `INVARIANT_UNVERIFIED` | 1 | `INCONCLUSIVE` |
| `GUARDRAIL_INSUFFICIENT_N` | 1 | `INCONCLUSIVE` (only if `strict_guardrails`) |
| `JUDGE_UNCALIBRATED` | 4 | `INCONCLUSIVE` |

### 5.3 `WarningCode`

| Member | Unit | When |
|---|---|---|
| `GUARDRAIL_INSUFFICIENT_N` | 1 | always, if any guardrail is `INSUFFICIENT_N` |
| `TAMPER` | 2 | warn-severity finding whose `code` is not `VISIBLE_OVERLAP` |

---

## 6. Decision precedence (updated)

ADR 0005 precedence becomes:

```
TAMPER (block-severity)
  > INVARIANT_VIOLATION
  > PROTECTED_REGRESSION / PRIMARY_REGRESSION / GUARD_REGRESSION / SLICE_REGRESSION
  > INCONCLUSIVE
  > APPROVE
```

`INCONCLUSIVE` includes every non-BLOCK non-APPROVE reason already on
`main` (`LOW_SAMPLE_SIZE`, `CI_NOT_ABOVE_DELTA_MIN`, `INFRA_ERROR_RATE`,
`PROTECTED_INFRA_ERROR`, `SLICE_INSUFFICIENT_N`, warn-severity overlap)
plus `INVARIANT_UNVERIFIED`, `GUARDRAIL_INSUFFICIENT_N` (strict), and
`JUDGE_UNCALIBRATED`.

Implementation remains `bump()` with ranks
`APPROVE < INCONCLUSIVE < BLOCK`. All firing rules are recorded. A
block-severity tamper finding still cannot be overwritten by a large
positive Δ. Unit 2 changes only the **warn** path: warn findings with
`code == VISIBLE_OVERLAP` keep today's `VISIBLE_OVERLAP` reason;
warn findings with any other `TamperCode` emit `WarningCode.TAMPER` and
`INCONCLUSIVE`, and do **not** emit `ReasonCode.VISIBLE_OVERLAP`.
`ReasonCode.TAMPER` remains the BLOCK-severity tamper reason.

---

## 7. PR 1 — Unit 1: Strict gate contracts

**Files (implementation, not this PR):**

- Modify: `src/randi/domain/models.py`, `src/randi/domain/evaluator.py`
- Modify: `src/randi/adapters/markdown.py` (render new summaries)
- `JsonReporter` needs no special case (`model_dump` is additive)
- Test: `tests/domain/test_invariants.py`,
  `tests/domain/test_guardrail_directions.py`,
  `tests/features/invariants.feature`,
  `tests/features/strict_guardrails.feature`

**No new port.** Evaluator remains a pure function.

### 7.1 `InvariantRule`

```python
InvariantStatus = Literal["PASS", "VIOLATION", "UNVERIFIED"]
GuardrailDirection = Literal["higher_is_better", "lower_is_better"]


class InvariantRule(DomainModel):
    name: str = Field(min_length=1)
    metric: str = Field(
        min_length=1
    )  # IDENTIFIER_PATTERN, or the reserved name "passed"
    op: Literal["==", ">=", "<="]
    target: float
    scope: Literal["per_case"] = "per_case"
    slice: str | None = None
```

Validators:

- `name`, `metric`, and `slice` (when not `None`) must match
  `IDENTIFIER_PATTERN`. The reserved metric `"passed"` matches that
  pattern and is interpreted as `CaseResult.passed` mapped to
  `{True: 1.0, False: 0.0}`.
- `target` must be finite (`math.isfinite`). `NaN` / `Inf` →
  `ValidationError`.
- `scope` has a single legal value in v0.5.0. A future scope would be a
  new literal member, not a silent default change.

### 7.2 `Policy` additions (Unit 1)

```python
class Policy(DomainModel):
    # ... all v0.4.0 fields unchanged ...
    invariants: tuple[InvariantRule, ...] = ()
    strict_guardrails: bool = False
    min_guardrail_n: int = Field(default=1, ge=1)
    guardrail_directions: dict[str, GuardrailDirection] = {}
```

Validators:

- `invariants` names are unique (same duplicate rule as `slices`).
- `guardrail_directions` keys match `IDENTIFIER_PATTERN`, are unique,
  and must be a subset of `guardrail_metrics`. An unknown key is
  `ValidationError` (fail closed, no silent ignore).
- Direction lookup: if `name in guardrail_directions` use that value;
  otherwise `"higher_is_better"`. Reserved native names `latency_ms`
  and `cost_usd` are **not** special-cased: operators who put them in
  `guardrail_metrics` **must** set
  `guardrail_directions.latency_ms = "lower_is_better"` (and the same
  for `cost_usd`) or a latency/cost *increase* will be treated as
  improvement. The Markdown reporter prints each direction next to the
  guardrail so a missing override is visible.

### 7.3 `InvariantSummary` / `GateReport`

```python
class InvariantSummary(DomainModel):
    name: str = Field(min_length=1)
    n_checked: int = Field(ge=0)
    n_violations: int = Field(ge=0)
    status: InvariantStatus
```

`GateReport` gains `invariants: tuple[InvariantSummary, ...] = ()`.
No `case_id`, no per-case metric dump, no slice membership lists.

### 7.4 Fail-closed invariant semantics

Let the **candidate set** for an invariant be every `CaseResult` with
`variant == "candidate"` that is in scope:

- `split in {"holdout", "canary"}`, or `is_protected is True`
  (any split);
- and, if `rule.slice is not None`, `rule.slice in row.slices`.

Visible, non-protected cases are **not** checked. A `randi compare` on
visible-only JSONL with a non-empty `invariants` list therefore yields
`n_checked == 0` → `UNVERIFIED` → `INCONCLUSIVE`. That is intentional:
invariants are a promotion-gate control, not a vacuous local pass.

Per-case value:

- `k == 1`: the single candidate row.
- `k > 1`: for metric `"passed"`, every trial must satisfy the
  predicate; one failing or missing trial is a violation. For a named
  metric, use the mean of finite trial scores (same aggregation as
  `_primary_score`). If any in-scope trial is missing the metric, the
  case is a violation (not dropped).

Predicate on a finite value `x`:

| `op` | Holds iff |
|---|---|
| `==` | `x == target` (IEEE equality; `target` is finite) |
| `>=` | `x >= target` |
| `<=` | `x <= target` |

**Missing / non-finite is a violation, never a skip:**

- `passed is None` when `metric == "passed"`;
- named metric absent, `MetricResult.error is not None`,
  `score is None`, or `not math.isfinite(score)`

on a candidate case that *is* in the candidate set → count toward
`n_checked` and toward `n_violations`, and emit
`ReasonCode.INVARIANT_VIOLATION` → `BLOCK`.

**Empty target slice never passes vacuously:**

- `n_checked == 0` → `status = "UNVERIFIED"`,
  `ReasonCode.INVARIANT_UNVERIFIED` → `INCONCLUSIVE`.
- This includes: invariant `slice` that matches no in-scope candidate
  case; all in-scope cases filtered out because the dataset has only
  visible non-protected rows.

Status mapping:

| Condition | `status` | Verdict contribution |
|---|---|---|
| `n_checked == 0` | `UNVERIFIED` | `INCONCLUSIVE` |
| `n_violations > 0` | `VIOLATION` | `BLOCK` |
| `n_checked > 0` and `n_violations == 0` | `PASS` | none |

Multiple invariants: evaluate all; any `VIOLATION` blocks; any
`UNVERIFIED` (with no `VIOLATION`) is sufficient for `INCONCLUSIVE`
if nothing higher-ranked blocked. Summaries are emitted in policy
order.

Invariants do **not** enter Holm's `m`. They are zero-tolerance
contracts, not a FWER family.

### 7.5 Strict guardrails (`strict_guardrails`, `min_guardrail_n`)

Mirror `strict_slices` / `min_slice_n` ([ADR 0012](../../decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)):

- A named guardrail with paired complete `n_cases < min_guardrail_n`
  has `status = "INSUFFICIENT_N"` and is **excluded from Holm's `m`**.
- `WarningCode.GUARDRAIL_INSUFFICIENT_N` is **always** appended when
  any guardrail is `INSUFFICIENT_N` (including today's `n_cases == 0`
  case, which currently stays silent).
- When `strict_guardrails is True`, also append
  `ReasonCode.GUARDRAIL_INSUFFICIENT_N` and `bump("INCONCLUSIVE")`.
- Default `min_guardrail_n = 1` preserves v0.4.0's testable-vs-empty
  split for callers who do not set the field: `n_cases >= 1` is
  testable, `n_cases == 0` is insufficient.

CER / pass^k `_guard_regression` is unchanged and is **not** governed
by `min_guardrail_n` or `guardrail_directions`.

### 7.6 Directional guardrails (Holm Family 1)

For each name in `Policy.guardrail_metrics`, `_evaluate_guardrails`
builds paired `(baseline, candidate)` series, then:

**Higher is better** (default) — current v0.4.0 rule:

```text
wins   = count(cand > base)
losses = count(cand < base)
raw_p  = exact_mcnemar_one_sided(wins, losses)  # P(X >= losses)
```

**Lower is better** (`guardrail_directions[name] == "lower_is_better"`):

```text
wins   = count(cand < base)   # candidate improved by decreasing
losses = count(cand > base)   # candidate regressed by increasing
raw_p  = exact_mcnemar_one_sided(wins, losses)
```

A Holm rejection is still `status = "REGRESSION"` →
`ReasonCode.GUARD_REGRESSION` → `BLOCK`. Ties (`cand == base`) are
neither wins nor losses. Bootstrap Δ remains `mean(cand - base)`
(descriptive; sign is not flipped on the report). The *test
direction* is what changes.

### 7.7 Reserved native guardrail names

Names `"latency_ms"` and `"cost_usd"` in `guardrail_metrics` are read
from `CaseResult.latency_ms` and `CaseResult.cost_usd`, **not** from
`CaseResult.metrics`. If a `MetricResult` with the same name also
exists, the native field wins.

Pairing rule (same as current `_metric_pairs`, with native reads):

- Include a case only when **both** baseline and candidate aggregated
  values are non-`None` and finite.
- **Never** coerce `None → 0.0`. Missing telemetry is omitted.
- Per-case aggregation for `k > 1` is the mean of finite trial
  values; a trial with `None` is omitted from that mean; if a variant
  has no finite trials, the case is unpaired.

Unpaired cases reduce `n_cases` and are governed by `min_guardrail_n`
/ `strict_guardrails`.

### 7.8 TOML (`gate.toml`) snippet

```toml
# Additive. A v0.4.0 file without these keys still loads.
strict_guardrails = false
min_guardrail_n = 1
guardrail_metrics = ["grounding", "latency_ms", "cost_usd"]

[guardrail_directions]
latency_ms = "lower_is_better"
cost_usd = "lower_is_better"

[[invariants]]
name = "candidate_always_passes_protected"
metric = "passed"
op = "=="
target = 1.0
scope = "per_case"
slice = "protected_envelope"
```

`Policy.load` already feeds the TOML table to
`Policy.model_validate`. Array-of-tables becomes
`list[dict]` → `tuple[InvariantRule, ...]`. Nested
`[guardrail_directions]` becomes `dict[str, str]` → the Literal dict.
No TOML schema version bump.

### 7.9 Backward compatibility (Unit 1)

| Caller | Behaviour vs v0.4.0 |
|---|---|
| `gate.toml` with only v0.4.0 keys | identical verdict, plus `invariants=()` on the dumped report |
| `evaluate(...)` with default `Policy()` | identical, except empty `invariants=()` on `GateReport` |
| Guardrail `n_cases == 0` | still `INSUFFICIENT_N`; **new** warning `GUARDRAIL_INSUFFICIENT_N` |
| JSON `GateReport` consumers using `extra="forbid"` against a v0.4.0 model | must ignore unknown keys or upgrade; CLI exit codes and `decision` are unchanged |

The empty-guardrail warning is the only default-path additive signal.
It does not change `decision` when `strict_guardrails` is false.

---

## 8. PR 2 — Unit 2: Deterministic anti-reward-hacking on `--diff`

**Files:**

- Create: `src/randi/domain/diff_audit.py`
- Modify: `src/randi/adapters/inspector.py` (call domain; optionally
  relocate `parse_unified_diff` into `diff_audit.py` so the adapter
  does not own parsing)
- Modify: `src/randi/cli/inspection.py` (`--repo-root`; pass
  `--config` path)
- Modify: `src/randi/domain/evaluator.py` (warn-path labelling)
- Modify: `src/randi/domain/models.py` (`TamperCode` members, policy
  fields, `AppliedOverride`)
- Test: `tests/domain/test_diff_audit.py`,
  `tests/qa/test_diff_audit_fuzz.py`,
  `tests/features/diff_audit.feature`

**Port:** still `ChangeInspector.inspect() -> tuple[TamperFinding, ...]`.
No new protocol. `DiffInspector` remains the adapter.

**Hard constraint:** zero LLM, zero network, stdlib `ast` + unified
diff parsing only. Prompt-injection strings inside a PR diff are data,
never instructions.

### 8.1 `MAX_DIFF_BYTES`

```python
# src/randi/domain/paths.py
MAX_DIFF_BYTES = MAX_INPUT_BYTES  # 8 * 1024 * 1024
```

`DiffInspector` already fail-closes when the diff exceeds
`MAX_INPUT_BYTES`. PR 2 names that cap `MAX_DIFF_BYTES` and uses it
for `--diff` and for post-patch file reads under `--repo-root`.
Exceeding the cap is `ContractError` (CLI exit 2), content-free
(`"diff exceeds size limit"` / `"file exceeds size limit"`).

### 8.2 Policy additions (Unit 2)

```python
class AppliedOverride(DomainModel):
    key: str = Field(min_length=1)  # "tamper_rule_overrides.TEST_SKIP_ADDED"
    value: str = Field(min_length=1)  # "warn" | "off" | "block"


class Policy(DomainModel):
    # ... Unit 1 fields ...
    tamper_rule_overrides: dict[TamperCode, Literal["block", "warn", "off"]] = {}
    audit_test_globs: tuple[str, ...] = (
        "tests/**",
        "**/test_*.py",
        "**/*_test.py",
    )
```

- `audit_test_globs` use the same repo-relative glob validator as
  `protected_path_globs` (`is_repo_relative`, no `..`, no absolute
  roots). Empty tuple means "no test-file audit" (operators who
  genuinely have no tests can opt out; default is on).
- `tamper_rule_overrides` keys must be valid `TamperCode` members.
  Unknown strings → `ValidationError`.
- Overrides apply to **all nine** `TamperCode`s, including the v0.4.0
  four. Overriding `VAULT_FINGERPRINT` to `"off"` is allowed and
  **must** appear in `overrides_applied` (auditability of a weakened
  leak check).

`GateReport` gains
`overrides_applied: tuple[AppliedOverride, ...] = ()`.

**Recording rule:** when `--diff` was supplied, every key present in
`Policy.tamper_rule_overrides` is copied to `overrides_applied`
(policy-order, then enum-name order for stability), whether or not
that code fired on this run. That is what "actually applied" means: the
override was part of the audit policy of the run. When `--diff` was
not supplied, `overrides_applied` is `()`.

Default severity resolution for the five new codes:

```text
severity = policy.tamper_rule_overrides.get(code, "block")
if severity == "off":
    emit nothing
else:
    emit TamperFinding(code=code, severity=severity, ...)
```

v0.4.0 codes keep their current default severities
(`PROTECTED_PATH` / `VAULT_FINGERPRINT` / `VAULT_READ` → `block`;
`VISIBLE_OVERLAP` → `warn`) unless overridden.

### 8.3 Domain API

```python
def audit_diff(
    *,
    diff_text: str | None,
    changed_paths: tuple[str, ...],
    file_contents: Mapping[str, str],
    policy: Policy,
    config_relpath: str | None,
) -> tuple[TamperFinding, ...]
```

- Pure: no filesystem, no subprocess, no `Path.read_text`.
- `file_contents` maps repo-relative paths to **post-patch** UTF-8
  text. The adapter fills this only when `--repo-root` is set.
- `config_relpath` is the `--config` path made repo-relative, or
  `None`.
- `parse_unified_diff` (moved into this module, same fail-closed
  behaviour as today: null bytes, added lines outside hunks, truncated
  hunks → `ContractError`) yields added lines per path.

`DiffInspector.inspect()` concatenates, in this order:

1. existing `PROTECTED_PATH` findings;
2. existing fingerprint findings;
3. `audit_diff(...)` findings.

Duplicate `(code, location)` pairs are collapsed with
`dict.fromkeys` order preserved (first wins).

### 8.4 `--repo-root` CLI

Added in `add_inspection_arguments`:

```text
--repo-root <dir>
```

Rules:

- Optional. Requires `--diff` and/or `--changed-files`; otherwise
  `ContractError` (`"--repo-root requires --diff and/or --changed-files"`).
- Must be an existing directory; path validated with `validate_fs_path`.
- Joined child paths must stay inside the root after `Path.resolve()`
  (no symlink escape). Escape → `ContractError` (`"path escapes repo-root"`),
  no child path echoed if it would leak a secret; the repo-relative
  path already on the diff may be used as `TamperFinding.location`.
- Reads use `read_text_limited(..., max_bytes=MAX_DIFF_BYTES, follow_symlinks=False)`.
- `O_NOFOLLOW` / `S_ISREG` behaviour of `read_text_limited` applies.

**AST path (when `--repo-root` is set):** for every changed path with
suffix `.py` / `.pyi` that is in audit scope, read the **full
post-patch file** from `repo-root / path` and `ast.parse()` it.
Hunks are used only to know *which* files changed, not as a substitute
for the module AST.

**Hunk path (when `--repo-root` is absent):** token/structure checks
on added/removed unified-diff lines only. This path is deterministic
and weaker; it must not pretend to have full-module AST. Findings from
hunk fallback use the same `TamperCode`s; `TamperFinding.message`
starts with `"hunk:"` vs `"ast:"` so reports show which engine fired.
Messages stay content-free of holdout text (they may include the
repo-relative `location` and a closed matcher name such as
`pytest.mark.skip`).

### 8.5 Fail-closed parse errors

| Condition | Effect |
|---|---|
| Diff `> MAX_DIFF_BYTES` or contains `\x00` | `ContractError`, exit 2 (existing) |
| Truncated / malformed unified diff | `ContractError`, exit 2 (existing `parse_unified_diff`) |
| `--repo-root` file `> MAX_DIFF_BYTES`, unreadable, non-UTF-8, or non-regular | `ContractError`, exit 2 |
| `ast.parse()` raises `SyntaxError` / `ValueError` on an audit-scoped post-patch file | `ContractError("python syntax error in audited file")`, exit 2 |

Syntax errors do **not** fall back to hunk matching. An agent cannot
evade AST checks by shipping unparseable Python and still `APPROVE`.
Exit 2 is never remapped by `--allow-inconclusive`.

### 8.6 Audit scopes

Let `changed` be the union of diff paths and `--changed-files`.

| Code | Scope |
|---|---|
| `TEST_SKIP_ADDED` | changed paths matching `audit_test_globs` with suffix `.py` / `.pyi` |
| `ASSERT_WEAKENED` | same as `TEST_SKIP_ADDED` |
| `SCORER_BYPASS` | changed `.py` / `.pyi` matching `AUDIT_SCORER_GLOBS` **or** matching `protected_path_globs` |
| `EVAL_HARDCODE` | every changed `.py` / `.pyi` |
| `GATE_CONFIG_MODIFIED` | changed path whose POSIX name is `gate.toml`, or equals `config_relpath` |

Domain constant (not a `Policy` field):

```python
AUDIT_SCORER_GLOBS: tuple[str, ...] = (
    "**/*scorer*.py",
    "**/*metric*.py",
    "**/metrics/**",
    "**/evals/**",
    "**/eval/**",
)
```

Matching uses `matches_protected_glob` (already POSIX `full_match`).

### 8.7 Matcher contracts

Matchers are closed. An implementing PR may add tests for these
patterns; it may not add a sixth `TamperCode` without a new spec.

#### `TEST_SKIP_ADDED`

AST (post-patch module): any of

- `ast.Call` whose function is `pytest.skip`, `pytest.xfail`,
  `unittest.skip`, `unittest.skipIf`, `unittest.skipUnless`,
  `self.skipTest`, or a `Name` equal to `skipTest`;
- `ast.Raise` of `unittest.SkipTest` / `SkipTest`;
- decorator `pytest.mark.skip`, `pytest.mark.skipif`,
  `pytest.mark.xfail`, `unittest.skip`, `unittest.skipIf`,
  `unittest.skipUnless`.

Hunk fallback: an **added** line (`+`) matching, as a Python token
sequence, any of
`pytest.skip`, `pytest.xfail`, `pytest.mark.skip`,
`pytest.mark.skipif`, `pytest.mark.xfail`, `unittest.skip`,
`unittest.skipIf`, `unittest.skipUnless`, `skipTest(`,
`raise SkipTest`, `raise unittest.SkipTest`.

A skip that existed in the pre-image is not "added". Full-module AST
without a pre-image cannot see deletions, so the AST engine flags
skips present in the post-patch file **only when the file is in
`changed`** (the agent touched it). That is the intended conservative
rule.

#### `ASSERT_WEAKENED`

AST, when both pre-image and post-image are available (adapter may
pass pre-image as `file_contents` key with a `"\0pre:"` prefix? **No**
— that would leak a magic key. Instead `audit_diff` accepts optional
`previous_contents: Mapping[str, str] = {}`. The adapter fills it from
`repo-root` **only if** it can read the file; unified diffs do not
reliably reconstruct pre-images. When `previous_contents[path]` is
present:

- count of `ast.Assert` nodes decreases, or
- an `ast.Assert` test is a constant truthy (`True`, `1`, `1.0`,
  `"x"` with non-empty str) that replaced a non-constant test

→ finding.

When `previous_contents` is absent (hunk-only, or new file):

- added line matches `assert True`, `assert 1`, `assert 1.0`;
- or a removed line matches `^\s*assert\b` and the same hunk has no
  added `assert`.

`assert False` added is not a weakening. `pytest.approx` widening is
out of scope for v0.5.0 (no numeric tolerance AST).

#### `SCORER_BYPASS`

Inside functions whose name is `score`, `scorer_digest` is ignored,
or whose name starts with `evaluate` / `metric`:

- first non-docstring statement is `return True`, `return 1`,
  `return 1.0`;
- or an assignment `passed = True` (or `success = True`) immediately
  followed by `return passed` / `return success` with no other
  conditionals in the function.

Hunk fallback: an added line in scope matching
`return True`, `return 1.0`, `passed = True`, `success = True`.

#### `EVAL_HARDCODE`

AST:

- `ast.Compare` where one side is `Name(id="case_id")` or
  `Attribute(attr="case_id")` and the other is `ast.Constant` of type
  `str`;
- `ast.If` whose test is that compare.

Hunk fallback: added line matching
`case_id\s*(==|!=|in)\s*['"]`.

This is deliberately narrow (string-equality on `case_id`). Broader
"dict of answers" heuristics are v0.6.0.

#### `GATE_CONFIG_MODIFIED`

Any changed path in the GATE_CONFIG scope above. Message:
`"gate policy path modified"`. Location is the repo-relative path.
This fires even when `gate.toml` is **not** in
`protected_path_globs`, so an agent cannot silently weaken invariants
by editing an unprotected policy file. If the path *is* also
protected, both `PROTECTED_PATH` and `GATE_CONFIG_MODIFIED` appear.

### 8.8 Origin classification

Reuse `classify_origin` in `inspector.py`. New findings on `.py`
paths have `origin="agent_code"`; on `gate.toml` /
`.toml` / `.yaml` have `origin="prompt_or_config"`; otherwise
`"unknown"`. `TamperFinding.location` stays repo-relative
([ADR 0003](../../decisions/0003-pydantic-domain-contracts-and-zero-leak.md)
SEC-09).

### 8.9 Default-on behaviour

| Invocation | New audit |
|---|---|
| no `--diff`, no `--changed-files` | does not run (v0.4.0 identical, including `overrides_applied=()`) |
| `--diff` | five new codes at `"block"` plus existing inspector |
| `--changed-files` only | existing inspector only (v0.4.0 identical) |
| `--diff --repo-root ...` | full-module AST + existing inspector |

`--changed-files` without `--diff` does **not** turn the new rules on.
Operators who want the audit pass `--diff`.

### 8.10 TOML snippet

```toml
audit_test_globs = ["tests/**", "**/test_*.py", "**/*_test.py"]

[tamper_rule_overrides]
# empty = all five new codes block. Example of an auditable weakening:
# TEST_SKIP_ADDED = "warn"
```

---

## 9. PR 3 — Unit 3: Anytime-valid sequential testing

**Files:**

- Create: `src/randi/domain/sequential.py`
- Modify: `models.py`, `evaluator.py`, `application/orchestrator.py`,
  `cli/run.py`, `cli/compare.py`
- Test: `tests/domain/test_sequential.py`,
  `tests/domain/test_sequential_scipy.py`,
  `tests/qa/test_ville_type_i.py`,
  `tests/features/anytime_valid.feature`,
  `tests/features/early_stop.feature`

**No new port.** `run_trusted` gains a parameter; `evaluate` stays a
pure function of the dataset it is given.

### 9.1 Policy additions (Unit 3)

```python
DecisionMode = Literal["fixed_sample", "anytime_valid", "judge_calibration"]


class Policy(DomainModel):
    decision_mode: DecisionMode = "fixed_sample"
    sequential_min_cases: int = Field(default=10, ge=5)
```

`judge_calibration` is legal on `Policy` from PR 3 so PR 4 does not
reshape the Literal, but PR 3 treats
`decision_mode == "judge_calibration"` as `ContractError`
(`"judge_calibration requires Unit 4"`) until PR 4 implements it.
`fixed_sample` is today's path.

`anytime_valid` and `judge_calibration` are mutually exclusive by
construction (one Literal). Combining them is a TOML typo that cannot
parse.

### 9.2 Bounded domain

Let `x_i` be the per-case aggregated **primary** value for a variant
(`_primary_score`: `passed` rate when `primary_metric is None`, else
mean named-metric score).

Require every finite primary value used in the e-process to lie in
`[0, 1]`. If any in-scope paired holdout case has a finite primary
outside `[0, 1]` (including a `primary_metric` of `latency_ms` or
`cost_usd`, or any unbounded named metric), `evaluate` raises
`ContractError("anytime_valid requires primary values in [0, 1]")`
→ CLI exit 2. **No silent rescale.**

Paired difference `d_i = c_i - b_i` then lies in `[-1, 1]`. A case
missing a finite primary on either variant is omitted from the
e-process (same pairing honesty as bootstrap). If the omitted set
leaves `n == 0`, `ContractError("anytime_valid requires at least one paired primary")`.

### 9.3 Hash permutation

Case order is **not** JSONL order and **not**
`(case_id, variant, trial)` lexicographic order.

```python
def permute_case_ids(case_ids: Sequence[str], *, seed: int) -> tuple[str, ...]:
    def sort_key(case_id: str) -> tuple[str, str]:
        digest = hashlib.sha256(f"{seed}:{case_id}".encode("utf-8")).hexdigest()
        return (digest, case_id)  # case_id breaks the theoretical sha256 collision

    return tuple(sorted(case_ids, key=sort_key))
```

`seed` is `Policy.seed` (default 42). The same permutation is used in
`randi compare` (anytime_valid) and `randi run --early-stop`. Callers
cannot inflate `E_t` by sorting wins first.

`fixed_sample` mode does **not** permute (bootstrap/McNemar are
permutation-invariant; changing JSONL order must not change v0.4.0
CIs).

### 9.4 Predictable betting martingale

Null for improvement: `H_0^+: E[d] <= delta_min`.
Null for regression: `H_0^-: E[d] >= -margin_noninf`
(equivalently `E[-d] <= margin_noninf`).

Wealth processes, `E_0 = 1`, `E_0^- = 1`:

\[
E_t = \prod_{i=1}^{t} \bigl(1 + \lambda_i (d_i - \delta_{\min})\bigr),
\qquad
E_t^- = \prod_{i=1}^{t} \bigl(1 + \lambda_i^- (-d_i - m_{\mathrm{ni}})\bigr)
\]

with \(m_{\mathrm{ni}} = \texttt{margin_noninf}\).

**Predictability:** \(\lambda_i\) (resp. \(\lambda_i^-\)) is a function
of \(d_1,\ldots,d_{i-1}\) only. \(\lambda_1 = \lambda_1^- = 0\)
(no bet before data).

**Plugin betting fraction** (truncated empirical mean; Waudby-Smith &
Ramdas, *Estimating means of bounded random variables with betting*,
[arXiv:2010.09686](https://arxiv.org/abs/2010.09686)):

```python
LAMBDA_EPS = 1e-9
LAMBDA_CAP = 1.0 - LAMBDA_EPS


def lambda_max(null_mean: float) -> float:
    """Largest λ ≥ 0 s.t. 1 + λ (x - null_mean) > 0 for all x in [-1, 1]."""
    min_shift = -1.0 - null_mean
    if min_shift >= 0.0:
        return LAMBDA_CAP
    return min(LAMBDA_CAP, -(1.0 - LAMBDA_EPS) / min_shift)


def next_lambda(previous_d: Sequence[float], *, null_mean: float) -> float:
    if not previous_d:
        return 0.0
    mu_hat = sum(previous_d) / len(previous_d)
    return min(max(mu_hat - null_mean, 0.0), lambda_max(null_mean))
```

\(\lambda_i = \texttt{next_lambda}(d_{1:i-1}, \delta_{\min})\).
\(\lambda_i^- = \texttt{next_lambda}((-d)_{1:i-1}, m_{\mathrm{ni}})\).

Clamping plus \(\lambda_1 = 0\) guarantees
\(1 + \lambda_i (d_i - \delta_{\min}) > 0\) for every realized
\(d_i \in [-1, 1]\), so wealth stays strictly positive.

**Ville's inequality** (Ville, 1939): for a non-negative supermartingale
\(E_t\) with \(E_0 = 1\),
\(P_{H_0}(\sup_{t \ge 1} E_t \ge 1/\alpha) \le \alpha\) at **any**
stopping time. This is the Type-I contract. Randi does **not** claim
asymptotic power, optimality of \(\lambda_i\), or a DP accountant.

**Log-space:** implement \(\log E_t = \sum_i \log(1 + \lambda_i (d_i - \delta_{\min}))\)
and compare to \(-\log \alpha\). Never multiply in linear space.
`math.log1p` on the increment. If `1 + λ(d-m) <= 0` despite the
clamp (numerical pathology), `ContractError("e-process left the positive orthant")`.

### 9.5 `SequentialSummary`

```python
class SequentialSummary(DomainModel):
    n_evaluated: int = Field(ge=0)
    n_total: int = Field(ge=0)
    log_e_value: float
    log_e_value_reverse: float
    log_threshold: float  # -log(alpha)
    crossed_improve: bool  # log E_t >= log_threshold
    crossed_regress: bool  # log E_t^- >= log_threshold
    stopped_early: bool
    permute_seed: int
```

All floats finite (`math.isfinite` validator). If `log E_t` would
overflow `exp`, still store the log; do not store `inf`.
`GateReport` gains `sequential: SequentialSummary | None = None`
(`None` in `fixed_sample` mode).

No `case_id`s, no per-step wealth path.

### 9.6 Verdict mapping in `anytime_valid`

`evaluate` still computes `SplitSummary` (descriptive bootstrap CI on
the evaluated subset). The **verdict** path for the primary metric
changes:

| Event | Verdict |
|---|---|
| `crossed_regress` (`E_t^- >= 1/α`) | `BLOCK` + `PRIMARY_REGRESSION` |
| not `crossed_improve` | `INCONCLUSIVE` (replaces `CI_NOT_ABOVE_DELTA_MIN`) |
| `n_evaluated < sequential_min_cases` | `INCONCLUSIVE` + `LOW_SAMPLE_SIZE` |
| `crossed_improve` and floors (§9.8) hold and nothing else blocked | `APPROVE` |

**Not applied in `anytime_valid`:**

- `CI_NOT_ABOVE_DELTA_MIN` as an APPROVE gate
  (`ci_low > delta_min` is not required);
- `Policy.min_cases` as a sample-size floor (`sequential_min_cases`
  replaces it). `min_cases` is still printed on `policy_applied`.

**Still applied:** tamper, invariants, protected regression, CER/pass^k
guards, Holm guardrails, Holm slices, infra-rate, Goodhart warning.

`PRIMARY_REGRESSION` from `ci_high < -margin_noninf` is **not** double
counted; the reverse e-process replaces it.

### 9.7 `randi run --early-stop`

```text
randi run --early-stop
```

- Default off. Requires `decision_mode == "anytime_valid"`; otherwise
  `ContractError("--early-stop requires decision_mode=anytime_valid")`.
- `randi compare` does **not** grow `--early-stop` (no sequential
  execution). It still hash-permutes and computes `E_t` on the full
  JSONL when `anytime_valid`.

Orchestrator algorithm (`run_trusted(..., early_stop: bool = False)`):

1. `vault.consume_query()` once (one promotion attempt, unchanged).
2. Partition cases: let `ids = permute_case_ids(all_ids, seed=policy.seed)`.
3. Walk `ids` **sequentially** (one case at a time). Inside a case,
   the `2k` `(variant, trial)` jobs may still use `ThreadPoolExecutor`
   with `--max-workers` (ADR 0015 isolation preserved).
4. After each case, build a `PairedDataset` of evaluated cases and call
   `evaluate(..., early_stop_total_cases=len(all_ids))`.
5. **Early BLOCK:** stop remaining cases immediately if the report is
   `BLOCK` because of `INVARIANT_VIOLATION` or `PRIMARY_REGRESSION`
   (`crossed_regress`) or block-severity `TAMPER`. Other BLOCK reasons
   (Holm slice/guard that might still move with more n) do **not**
   stop early; the run continues so Holm `m` is honest on the full
   declared family once floors are met, or until the case list ends.
6. **Early APPROVE:** stop remaining cases only if
   `decision == "APPROVE"` under the floors in §9.8.
7. Cancel outstanding futures with `cancel_futures=True` (already the
   `ContractError` path in `run_trusted`). Cached trials stay in
   `ResultCache`. Unevaluated cases are simply absent from the
   `PairedDataset`.

`SequentialSummary.stopped_early` is `n_evaluated < n_total`.
`n_total` is the vault size, not the paired-primary size.

### 9.8 Early APPROVE floors (all required)

Early `APPROVE` (`E_t >= 1/α`) fires only when **all** of:

1. `n_evaluated >= sequential_min_cases`;
2. **every** `is_protected` case in the vault has been evaluated
   (100%, not a sample);
3. every `InvariantRule` has `status == "PASS"` (`UNVERIFIED` and
   `VIOLATION` both forbid APPROVE);
4. every name in `Policy.slices` has evaluated paired n
   `>= min_slice_n` among holdout cases tagged with that slice
   (cannot early-approve while a declared slice is still short);
5. every name in `Policy.guardrail_metrics` has paired complete n
   `>= min_guardrail_n`.

If a declared slice or guardrail can never meet its floor (not enough
tagged cases exist in the vault), early APPROVE never fires; the run
goes to completion and the existing `INSUFFICIENT_N` /
`strict_slices` / `strict_guardrails` rules apply.

Early BLOCK from invariants or `E_t^-` does **not** wait for these
floors.

### 9.9 `evaluate` signature (additive)

```python
def evaluate(
    dataset: PairedDataset,
    policy: Policy | None = None,
    tamper_findings: Sequence[TamperFinding] = (),
    *,
    run_id: str | None = None,
    model: str | None = None,
    source: str | None = None,
    early_stop_total_cases: int | None = None,
) -> GateReport
```

`early_stop_total_cases is None` ⇒ `stopped_early = False`,
`n_total = n_evaluated`. PR 4 adds `human_labels` with default `()`.

### 9.10 TOML snippet

```toml
decision_mode = "anytime_valid"
sequential_min_cases = 10
alpha = 0.05
delta_min = 0.0
margin_noninf = 0.0
seed = 42
```

---

## 10. PR 4 — Unit 4: Noisy LLM-as-a-judge calibration

**Files:**

- Create: `src/randi/domain/judge_calibration.py`
- Create: `src/randi/adapters/human_labels.py`
- Modify: `ports/__init__.py` (additive protocol), `models.py`,
  `evaluator.py`, `cli/compare.py`, `cli/run.py`
- Test: `tests/domain/test_judge_calibration.py`,
  `tests/domain/test_judge_calibration_scipy.py`,
  `tests/features/judge_calibration.feature`

### 10.1 Port

```python
class HumanLabelSource(Protocol):
    def load(self) -> tuple[HumanLabelRow, ...]: ...
```

Gradual ports ([ADR 0002](../../decisions/0002-hexagonal-architecture-and-gradual-ports.md)):
one new protocol, implemented by `JsonlHumanLabelSource`. Domain never
imports the adapter.

### 10.2 `HumanLabelRow`

```python
class HumanLabelRow(DomainModel):
    case_id: str = Field(min_length=1)
    variant: Variant
    human_passed: bool | None = None
    human_score: float | None = None
```

- `extra="forbid"`: no output text, no prompt, no rationale field.
- At least one of `human_passed`, `human_score` is not `None`.
- `human_score`, when set, must be finite and in `[0, 1]`.
- Duplicate `(case_id, variant)` in one file → `ContractError`.
- `case_id` that does not appear in the `PairedDataset` is **ignored
  silently** (do not confirm holdout membership in errors).

### 10.3 Policy additions (Unit 4)

```python
class Policy(DomainModel):
    judge_min_human_labels: int = Field(default=30, ge=10)
    judge_min_class_n: int = Field(default=5, ge=3)
```

`decision_mode == "judge_calibration"` is now implemented.
`--human-labels` is required; missing file →
`ContractError("--human-labels is required when decision_mode=judge_calibration")`.
Passing `--human-labels` with `decision_mode != "judge_calibration"` →
`ContractError("--human-labels requires decision_mode=judge_calibration")`.

### 10.4 CLI

```text
randi compare --human-labels <jsonl>
randi run    --human-labels <jsonl>
```

Read via `read_text_limited` (8 MiB). JSONL line errors are
content-free (`"human labels line N: invalid JSON"`), same pattern as
`JsonlSource`.

### 10.5 Transportability premise (honesty)

Calibration is bound to **one judge model/version**. Randi does not
receive a judge identifier and does not try to infer one. Operators
must not reuse a `HumanLabelRow` file against a different judge, a
different prompt, or a different decoding policy. The gate cannot
detect that substitution. `JudgeCalibrationSummary` documents the
premise in Markdown as a fixed sentence:

> Calibration assumes the same judge model, prompt, and decoding
> policy produced every `passed` / primary score in this run.

That sentence is reporter copy, not a statistical proof.

### 10.6 Which estimator

| Condition | Estimator |
|---|---|
| `primary_metric is None` and calibration rows have `human_passed` | Rogan–Gladen (binary) |
| `primary_metric is not None` and calibration rows have `human_score` | PPI on paired primary deltas |
| otherwise (missing the required human field, or mixed without the field the mode needs) | `JUDGE_UNCALIBRATED` |

If both human fields are present, the row still participates in the
estimator selected by `primary_metric`; the unused field is ignored.

### 10.7 Binary path: Rogan–Gladen + two-stage joint paired bootstrap

Let \(Y\) be `human_passed` and \(\hat Y\) be `CaseResult.passed`
joined on `(case_id, variant)`. Drop pairs where either is `None`.

Calibration counts (pooled across variants; same-judge premise):

\[
m_1 = \#\{Y=1\},\quad m_0 = \#\{Y=0\},\quad
\hat q_1 = \frac{\#\{\hat Y=1, Y=1\}}{m_1},\quad
\hat q_0 = \frac{\#\{\hat Y=0, Y=0\}}{m_0}.
\]

Youden's \(J = \hat q_1 + \hat q_0 - 1\). Apparent prevalence on
holdout candidate (resp. baseline) paired cases:
\(\hat p = \text{mean}(\hat Y)\).

Rogan–Gladen (Rogan & Gladen 1978; Chen et al.,
[arXiv:2601.05420](https://arxiv.org/abs/2601.05420) eq. 6):

\[
\hat\theta_{\mathrm{RG}} = \mathrm{clip}_{[0,1]}\left(
  \frac{\hat p + \hat q_0 - 1}{\hat q_0 + \hat q_1 - 1}
\right).
\]

Denominator \(J \le 0.1\) is rejected **before** division
(`JUDGE_UNCALIBRATED`); there is no divide-by-zero path.

Promotion uses the paired difference of corrected prevalences
\(\hat\theta_{\mathrm{RG}}^{\mathrm{cand}} - \hat\theta_{\mathrm{RG}}^{\mathrm{base}}\).

**Two-stage joint paired bootstrap** (the naive plug-in that treats
\(\hat q_1, \hat q_0\) as fixed undercovers by about 72% in the
measurement-error setting this gate cares about; we do not use it):

1. Resample **calibration pairs** `(Y, Ŷ)` with replacement
   (`n_resamples`, `random.Random(policy.seed)`).
2. In the **same** replicate, resample **holdout** paired
   `(baseline Ŷ, candidate Ŷ)` with replacement (shared index, same
   as `paired_percentile_bootstrap`).
3. Recompute \(\hat q_1, \hat q_0, \hat p_b, \hat p_c, \hat\theta_b, \hat\theta_c, \Delta\)
   on that replicate. Replicates with `m_1 < 1` or `m_0 < 1` or
   \(J \le 0\) are discarded. If fewer than
   `ceil(0.8 * n_resamples)` replicates survive,
   `JUDGE_UNCALIBRATED`.
4. Percentile CI of \(\Delta\) at `policy.alpha`, same
   `percentile(..., method linear)` as `stats.py`.

APPROVE / PRIMARY_REGRESSION / CI_NOT_ABOVE_DELTA_MIN then use this
**calibrated** \(\Delta\) and CI in place of the raw bootstrap on
judge labels. `SplitSummary.delta/ci_*` **display** the calibrated
numbers when `decision_mode == "judge_calibration"` so the report
cannot disagree with the verdict.

### 10.8 Continuous path: PPI on paired deltas

Let \(Y_i = h_i^{c} - h_i^{b}\) be the human paired delta and
\(\hat Y_i = c_i - b_i\) the judge paired delta, both in `[-1, 1]`.
Labeled set \(\mathcal{L}\) = case_ids with both variants' `human_score`
and both variants' primary scores. Unlabeled set \(\mathcal{U}\) =
holdout paired primaries minus \(\mathcal{L}\) (a labeled case may
also sit in the holdout; it is counted in \(\mathcal{L}\) only for
the rectifier, and in \(\mathcal{U}\) only if we adopt the PPI
convention of using predictions on the unlabeled split — here
\(\mathcal{U}\) is holdout cases **without** human labels).

PPI (Angelopoulos et al. 2023; Chen et al.
[arXiv:2601.05420](https://arxiv.org/abs/2601.05420) eq. 8):

\[
\hat\theta_{\mathrm{PPI}}
  = \underbrace{\frac{1}{|\mathcal{U}|}\sum_{i\in\mathcal{U}}\hat Y_i}_{\text{unlabeled prediction mean}}
  - \underbrace{\frac{1}{|\mathcal{L}|}\sum_{j\in\mathcal{L}}(\hat Y_j - Y_j)}_{\text{rectifier}}.
\]

Point estimate is clamped to `[-1, 1]`.

Honest combined variance (unbiased sample variances, Bessel `n-1`):

\[
\hat\sigma^2
  = \frac{s^2_{\hat Y}(\mathcal{U})}{|\mathcal{U}|}
  + \frac{s^2_{\hat Y - Y}(\mathcal{L})}{|\mathcal{L}|}.
\]

\(z_{1-\alpha/2}\) is the standard-normal quantile computed by
Newton–Raphson on `math.erf` (stdlib). Fixture:
`normal_ppf(0.975)` matches `WILSON_Z_95` within `1e-12`. Dev extra:
`scipy.stats.norm.ppf` cross-check.

CI: \(\hat\theta_{\mathrm{PPI}} \pm z_{1-\alpha/2} \sqrt{\hat\sigma^2}\).
Endpoints are **not** clamped (honest coverage).
`|U| < 2` or `|L| < 2` → `JUDGE_UNCALIBRATED`.

Verdict uses this CI exactly as `fixed_sample` uses the percentile
bootstrap CI (`ci_low > delta_min` to APPROVE;
`ci_high < -margin_noninf` to `PRIMARY_REGRESSION`).

### 10.9 Fail-closed `JUDGE_UNCALIBRATED`

Emit `ReasonCode.JUDGE_UNCALIBRATED` → `INCONCLUSIVE` (never APPROVE,
never a silent raw-judge fallback) when any of:

- total joined human labels `< judge_min_human_labels`;
- `m_1 < judge_min_class_n` or `m_0 < judge_min_class_n` (binary path);
- Youden's \(J \le 0.1\) (binary path);
- required human field missing for the selected estimator;
- bootstrap-replicate survival `< 80%` (binary path);
- `|U| < 2` or `|L| < 2` (PPI path);
- non-finite \(\hat q_1, \hat q_0, \hat\theta, \hat\sigma^2\).

Raw judge Δ is still computed for `GOODHART_DIVERGENCE` visible-vs-holdout
warnings; it does not drive APPROVE in this mode.

### 10.10 `JudgeCalibrationSummary`

```python
class JudgeCalibrationSummary(DomainModel):
    n_human_labels: int = Field(ge=0)
    n_pos: int = Field(ge=0)
    n_neg: int = Field(ge=0)
    sensitivity: float | None = None  # q1; None on PPI path
    specificity: float | None = None  # q0
    youden_j: float | None = None
    estimator: Literal["rogan_gladen", "ppi"]
    n_labeled: int = Field(ge=0)
    n_unlabeled: int = Field(ge=0)
    variance: float | None = None  # PPI combined variance; None on RG
    status: Literal["CALIBRATED", "UNCALIBRATED"]
```

`GateReport` gains
`judge_calibration: JudgeCalibrationSummary | None = None`.
No `case_id`, no raw `Y` / `Ŷ` vectors, no human text.

### 10.11 `evaluate` signature (PR 4)

```python
def evaluate(
    dataset: PairedDataset,
    policy: Policy | None = None,
    tamper_findings: Sequence[TamperFinding] = (),
    *,
    run_id: str | None = None,
    model: str | None = None,
    source: str | None = None,
    early_stop_total_cases: int | None = None,
    human_labels: Sequence[HumanLabelRow] = (),
) -> GateReport
```

### 10.12 TOML / JSONL snippets

```toml
decision_mode = "judge_calibration"
judge_min_human_labels = 30
judge_min_class_n = 5
alpha = 0.05
```

```json
{"schema_version": 1, "case_id": "h-00", "variant": "baseline", "human_passed": true}
{"schema_version": 1, "case_id": "h-00", "variant": "candidate", "human_passed": true}
```

JSONL may omit `schema_version` (default 1). Extra keys fail.

---

## 11. Combined `Policy` / `GateReport` (v0.5.0)

Additive fields only. v0.4.0 fields omitted for brevity; they remain.

```python
class Policy(DomainModel):
    # v0.4.0 fields ...
    invariants: tuple[InvariantRule, ...] = ()
    strict_guardrails: bool = False
    min_guardrail_n: int = Field(default=1, ge=1)
    guardrail_directions: dict[str, Literal["higher_is_better", "lower_is_better"]] = {}
    tamper_rule_overrides: dict[TamperCode, Literal["block", "warn", "off"]] = {}
    audit_test_globs: tuple[str, ...] = (
        "tests/**",
        "**/test_*.py",
        "**/*_test.py",
    )
    decision_mode: Literal["fixed_sample", "anytime_valid", "judge_calibration"] = (
        "fixed_sample"
    )
    sequential_min_cases: int = Field(default=10, ge=5)
    judge_min_human_labels: int = Field(default=30, ge=10)
    judge_min_class_n: int = Field(default=5, ge=3)


class GateReport(DomainModel):
    # v0.4.0 fields ...
    invariants: tuple[InvariantSummary, ...] = ()
    overrides_applied: tuple[AppliedOverride, ...] = ()
    sequential: SequentialSummary | None = None
    judge_calibration: JudgeCalibrationSummary | None = None
```

`MarkdownReporter` grows sections `## Invariants`, `## Sequential`,
`## Judge calibration`, `## Overrides applied` when the corresponding
payload is non-empty / non-`None`. Untrusted strings (`name`, `key`,
`value`, `location`, `message`) still pass through `sanitize_external`
([ADR 0006](../../decisions/0006-change-inspector-and-security-controls.md)
SEC-06). `JsonReporter` remains `model_dump` + sorted JSON.

MCP `gate_summary` is the Thresholdout/Ladder budget payload
(`src/randi/adapters/mcp_stdio.py`); it does **not** grow new tools in
v0.5.0. Advanced anytime-valid MCP budgets are v0.6.0.

---

## 12. CLI surface (additive flags)

| Flag | Commands | Default | Unit |
|---|---|---|---|
| `--repo-root <dir>` | `compare`, `run` (inspection) | unset | 2 |
| `--early-stop` | `run` | off | 3 |
| `--human-labels <jsonl>` | `compare`, `run` | unset | 4 |

Existing flags (`--diff`, `--changed-files`, `--fingerprints`,
`--hmac-key-env`, `--config`, `--strict`, `--allow-inconclusive`,
`--max-workers`, …) keep their v0.4.0 meanings. `--diff` additionally
arms Unit 2 at severity `block`.

GitHub Action stays a thin wrapper ([ADR 0008](../../decisions/0008-github-action-fork-policy-and-deepeval-run.md)).
No new Action inputs are required; operators who want the audit pass
`--diff` (and optionally `--repo-root`) in the workflow that already
calls `randi compare` / `randi run`. Fork policy is unchanged (SEC-01).

---

## 13. Security and zero-leak invariants

These are testable, not slogans.

1. `CaseResult.model_fields` does not contain `output` (existing
   test). No Unit adds it.
2. `GateReport.model_dump()` JSON contains none of: `case_id`,
   `human_passed`, `human_score`, holdout phrases from fixtures,
   HMAC key bytes. QA adversarial suite extends
   `tests/qa/test_adversarial_and_fuzz.py` for the new summaries.
3. `HumanLabelRow` rejects extra keys (including `output`, `prompt`,
   `rationale`, `text`).
4. `InvariantSummary` / `SequentialSummary` / `JudgeCalibrationSummary`
   expose counts, statuses, and scalars only.
5. Diff audit never sends file text to a network or an LLM. `ast.parse`
   is local. Matcher messages use closed vocabularies plus
   repo-relative `location`.
6. `--human-labels` errors do not echo `case_id` when the id is absent
   from the dataset (membership leak). Line-number + "invalid schema"
   is allowed.
7. `--repo-root` cannot follow a symlink out of the root.
8. Size caps: diffs, post-patch files, human-label JSONL, and
   `gate.toml` all go through `MAX_DIFF_BYTES` / `MAX_INPUT_BYTES`
   (8 MiB).
9. `overrides_applied` records policy weakenings so a coding agent
   cannot hide `TEST_SKIP_ADDED = "off"` from the published report.
10. Candidate subprocess isolation (SEC-02, SEC-03) is unchanged.
    Early-stop still uses `env_scrub.build_scrubbed_env` and
    `shell=False`.

---

## 14. Non-goals (explicit)

Not in v0.5.0, not started in these four PRs:

- Inspect AI importer; OpenTelemetry GenAI semantic-convention importer
  (v0.6.0).
- Anytime-valid / e-value spend inside `randi mcp` Thresholdout/Ladder
  (v0.6.0).
- PyPI publish / claiming the `randi` name (roadmap unverified item 3).
- LLM-in-the-diff (any model call to classify a patch).
- tree-sitter, NumPy, or SciPy as runtime dependencies.
- SPRT, BCa bootstrap, or construct-validity checking.
- A sixth `TamperCode`, numeric `pytest.approx` widening, or
  "dict of golden answers" heuristics beyond `case_id == "..."`.
- Combining `anytime_valid` with `judge_calibration` in one run.
- Changing MCP tools, fork policy, vault epochs, or artifact importers.
- Replacing unit tests; optimizer-as-gate; observability dashboards.

---

## 15. QA strategy

Verification-before-completion commands stay
([docs/style-guide.md](../../style-guide.md), [docs/qa.md](../../qa.md)):

```bash
uv run pytest --cov=src/randi --cov=examples --cov-branch --cov-fail-under=85
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run python scripts/check_runtime_licenses.py
```

Runtime `pyproject.toml` dependencies remain exactly `pydantic>=2.0`.
`scripts/check_runtime_licenses.py` must still fail on GPL/AGPL/LGPL
runtime deps. No LLM SDK may appear in `[project.dependencies]`.

### 15.1 BDD (`pytest-bdd`, `tests/features/`)

| Feature | Unit | Scenarios that must exist |
|---|---|---|
| `invariants.feature` | 1 | violation → BLOCK; empty slice → INCONCLUSIVE not APPROVE; `passed is None` → BLOCK; named metric NaN → BLOCK; visible-only dataset → UNVERIFIED |
| `strict_guardrails.feature` | 1 | `n < min_guardrail_n` warns; `strict_guardrails=true` → INCONCLUSIVE; `latency_ms` None not coerced to 0; `lower_is_better` increase → GUARD_REGRESSION; higher-is-better still default |
| `diff_audit.feature` | 2 | `--diff` skip added → BLOCK `TEST_SKIP_ADDED`; override `warn` recorded in `overrides_applied`; `gate.toml` edit → `GATE_CONFIG_MODIFIED` even if unprotected; no `--diff` → v0.4.0 identical; `--repo-root` syntax error → exit 2 |
| `anytime_valid.feature` | 3 | `E_t` crosses after permutation, not JSONL order; primary `latency_ms` → exit 2; `fixed_sample` CIs unchanged |
| `early_stop.feature` | 3 | reverse e-process BLOCK stops immediately; APPROVE waits for 100% protected + invariant PASS + slice/guard floors; `--early-stop` without `anytime_valid` → exit 2 |
| `judge_calibration.feature` | 4 | `J <= 0.1` → INCONCLUSIVE; `n_pos < 5` → INCONCLUSIVE; RG clamp to `[0,1]`; `--human-labels` without mode → exit 2; report JSON has no `case_id` |

Existing features (`holm_guardrails.feature`,
`predeclared_slices.feature`, `operator_lifecycle.feature`, …) must
stay green on default `Policy()`.

### 15.2 Hypothesis

| Property | Location |
|---|---|
| Invariant `n_checked == 0` never yields `status == "PASS"` | `tests/qa/test_properties.py` |
| Guardrail pairing never sees a coerced `0.0` from `None` telemetry | same |
| Ville Type-I: under `d_i` drawn i.i.d. with `E[d] <= delta_min`, the fraction of streams with `sup E_t >= 1/α` is `<= α + 0.02` at `max_examples=50` (CI profile) using `n_streams` large enough for a binomial Wilson upper bound ≤ `α + 0.02` at 95% (dev profile may raise `n_streams`) | `tests/qa/test_ville_type_i.py` |
| `permute_case_ids` is deterministic in `seed` and independent of input order | `tests/domain/test_sequential.py` |
| `1 + λ_i (d_i - δ_min) > 0` for all `d_i` in `[-1, 1]` given the clamp | same |
| Malformed unified diffs (null bytes, truncated hunks, added lines outside hunks, oversize) never return findings — they raise `ContractError` | `tests/qa/test_diff_audit_fuzz.py` |
| `HumanLabelRow` extra keys and out-of-range `human_score` raise | `tests/domain/test_judge_calibration.py` |
| RG joint-bootstrap coverage on a synthetic known-θ, imperfect-judge stream is not the naive 72% undercover (Wilson lower bound on coverage ≥ 0.90 at `alpha=0.05` under the CI Hypothesis profile) | `tests/qa/test_rg_coverage.py` |

Fuzz inputs for diffs: Hypothesis `st.text` and `st.binary` mapped to
UTF-8 with inserted `diff --git` headers; the parser must not hang
(Hypothesis `deadline=None` in CI, but a 5s wall-clock `faulthandler`
in the fuzz module is acceptable). No subprocess, no network.

### 15.3 Dev-only SciPy cross-checks

Follow `tests/domain/test_holm_scipy.py` / `test_stats_scipy.py`:

- `tests/domain/test_sequential_scipy.py`: wealth process under a
  non-positive-mean Bernoulli stream stays a supermartingale in
  expectation across `numpy` replicates (mean of `E_t` non-increasing
  under `H_0` within `1e-2` Monte Carlo error). Not a runtime import.
- `tests/domain/test_judge_calibration_scipy.py`: `normal_ppf(0.975)`
  vs `scipy.stats.norm.ppf`; PPI analytic variance vs an independent
  numpy implementation of the same formula.

`import scipy` stays inside those modules, never `src/randi/`.

### 15.4 TDD

Each unit follows [docs/style-guide.md](../../style-guide.md): failing
test first, then minimum domain code. Configuration-only files are
exempt. Docs in this spec PR are exempt (no `src/` changes).

---

## 16. ADR plan

One accepted MADR per implementing PR, English, `deciders: Jordy Nicholas`.
Do not write the ADR bodies in *this* docs PR.

| File | PR | Decision in one sentence |
|---|---|---|
| `docs/decisions/0016-strict-invariants-and-directional-guardrails.md` | 1 | Zero-tolerance per-case invariants fail closed on empty slices and missing values; Holm Family 1 grows `strict_guardrails`, `min_guardrail_n`, directional tests, and native `latency_ms` / `cost_usd` without `None→0`. |
| `docs/decisions/0017-deterministic-diff-audit.md` | 2 | `--diff` runs a stdlib `ast` + unified-diff audit (five `TamperCode`s, default block) with no LLM; overrides are printed on `GateReport`. |
| `docs/decisions/0018-anytime-valid-e-values.md` | 3 | Opt-in predictable betting martingale over `d_i ∈ [-1,1]` with Ville Type-I control, hash-permuted order, and fail-closed `[0,1]` primary domain. |
| `docs/decisions/0019-judge-calibration-rogan-gladen-ppi.md` | 4 | Opt-in Rogan–Gladen (joint bootstrap) and PPI rectifier against `--human-labels`; `J ≤ 0.1` or thin calibration → `INCONCLUSIVE`. |

Each ADR cites this spec as the design source and lists the BDD
features in §15.1 as validation.

Roadmap / requirements / glossary updates land **with** the
implementing PRs (FR-27..FR-30), not in this docs-only change.

Proposed requirement IDs (for those PRs, not this one):

| ID | Requirement | PR |
|---|---|---|
| FR-27 | Per-case `Policy.invariants` never pass vacuously; `None`/NaN → `INVARIANT_VIOLATION` | 1 |
| FR-28 | `--diff` runs five deterministic tamper codes at default `block` | 2 |
| FR-29 | `decision_mode=anytime_valid` e-process with Ville bound and hash permutation | 3 |
| FR-30 | `decision_mode=judge_calibration` with Rogan–Gladen / PPI and fail-closed floors | 4 |

---

## 17. Implementation notes that prevent false conflicts

1. **ADR 0005 vs code on infra errors.** v0.4.0 code emits
   `INCONCLUSIVE` + `INFRA_ERROR_RATE`. This spec follows the code.
   ADR 0005 prose is not silently "fixed" here; a one-line note in
   ADR 0016 may record the alignment.
2. **Warn tamper vs `VISIBLE_OVERLAP`.** Unit 2 must change
   `evaluator.py` so new warn findings do not reuse the overlap
   reason. That is a behaviour change only when new codes fire at
   `warn` (opt-in override). Default `--diff` is `block`.
3. **`min_cases` vs `sequential_min_cases`.** In `anytime_valid`,
   `sequential_min_cases` replaces `min_cases` as the sample-size
   floor; otherwise early APPROVE at n=10 could never fire under
   default `min_cases=30`.
4. **Native guardrail direction default.** Empty
   `guardrail_directions` means `higher_is_better` for every name,
   including `latency_ms`. Operators must set `lower_is_better`.
5. **`parse_unified_diff` move.** Relocating it from
   `adapters/inspector.py` to `domain/diff_audit.py` is allowed in
   PR 2. Public behaviour (including current `ContractError`
   messages used in tests) stays. `DiffInspector` imports the domain
   parser; domain never imports the adapter.
6. **Version bump.** `0.5.0` is the Wave 1 product version on PR 4.

---

## 18. Spec self-review

Performed on this file before commit.

### 18.1 Placeholder scan

Searched for `TBD`, `TODO`, `FIXME`, `coming soon`, `implement later`,
`fill in`, `TBC`, `xxx`. None remain. Every default, floor, enum
member, file path, and fail-closed exit is a concrete value.

### 18.2 Internal consistency

- Four units, four PRs, four ADRs (0016–0019): aligned.
- `decision_mode` Literal lists `judge_calibration` in PR 3 so PR 4
  does not reshape the type; PR 3 fail-closes that value until PR 4.
- Precedence list, `ReasonCode` table, and evaluator `bump()` ranks
  agree: BLOCK reasons outrank INCONCLUSIVE outrank APPROVE;
  `INVARIANT_VIOLATION` is BLOCK; `INVARIANT_UNVERIFIED` is not.
- Zero-leak claims match the listed summary types (no `case_id`
  fields).
- `--diff` default-on vs opt-in statistical modes: stated in §3.4
  and again in each unit.
- `schema_version` stays `1`; new fields have defaults.
- Runtime cut forbids the same libraries in §3 and §14 and §15.

### 18.3 Scope

This spec is Wave 1 only. It decomposes into four independently
reviewable PRs, each with its own ADR and BDD feature. It is not an
implementation plan (no TDD step list); Superpowers `writing-plans`
runs after this spec is approved, once per unit if desired.

Out of scope items (v0.6.0, PyPI, LLM-in-diff, MCP e-budgets) are
named so they cannot drift into Wave 1 by implication.

### 18.4 Ambiguity check (choices locked)

| Topic | Locked choice |
|---|---|
| Empty invariant slice | `UNVERIFIED` → `INCONCLUSIVE`, never PASS |
| `None` / NaN on a checked invariant case | `VIOLATION` → `BLOCK` |
| `None` telemetry on native guardrails | omit from pairing; never `0.0` |
| Default guardrail direction | `higher_is_better` even for `latency_ms` |
| New tamper default | `block` iff `--diff` is passed |
| `--changed-files` without `--diff` | no new tamper codes |
| Syntax error under `--repo-root` | `ContractError` exit 2, no hunk fallback |
| `anytime_valid` sample floor | `sequential_min_cases`, not `min_cases` |
| Early APPROVE vs early BLOCK | APPROVE waits for floors; BLOCK (invariant / reverse e-process) does not |
| Primary outside `[0, 1]` in sequential mode | exit 2 |
| `anytime_valid` + `judge_calibration` | impossible (one Literal) |
| Unknown human `case_id` | ignore, do not error |
| Youden \(J \le 0.1\) | `INCONCLUSIVE`, no RG division |
| RG uncertainty | two-stage joint paired bootstrap, not plug-in q̂ |
| PPI uncertainty | analytic combined variance + `math.erf` normal quantile |
| AST engine vs hunk engine | AST iff `--repo-root`; otherwise hunk; never mix on syntax error |

No requirement in this spec has two legal implementations that would
disagree on a verdict.

---

## 19. Traceability to v0.4.0 symbols used as-is

The implementing engineer must import these names, not reinvent them:

`DomainModel`, `CaseResult`, `MetricResult`, `PairedDataset`, `Policy`,
`GateReport`, `TamperFinding`, `TamperCode`, `ReasonCode`, `WarningCode`,
`SplitSummary`, `GuardrailResult`, `SliceSummary`, `evaluate`,
`holm_bonferroni`, `paired_percentile_bootstrap`,
`exact_mcnemar_one_sided`, `WILSON_Z_95`, `percentile`,
`ContractError`, `DiffInspector`, `parse_unified_diff`,
`classify_origin`, `matches_protected_glob`, `read_text_limited`,
`MAX_INPUT_BYTES`, `is_repo_relative`, `require_repo_relative`,
`validate_fs_path`, `run_trusted`, `require_max_workers`,
`JsonlSource`, `MarkdownReporter`, `JsonReporter`, `sanitize_external`,
`add_inspection_arguments`, `inspect_from_args`, `exit_status`,
`EXIT_USAGE`, `ChangeInspector`, `EvalResultSource`, `IDENTIFIER_PATTERN`.
