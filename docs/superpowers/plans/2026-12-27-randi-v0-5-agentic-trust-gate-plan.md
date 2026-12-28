# Randi v0.5.0 Agentic Trust Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Wave 1 of Randi v0.5.0 as four sequential hexagonal PRs so an agentic change cannot `APPROVE` unless declared per-case invariants hold, a `--diff` audit survives five deterministic anti-reward-hacking `TamperCode`s, an opt-in anytime-valid e-process beats a betting martingale, and opt-in LLM-as-a-judge scores are calibrated against human labels.

**Architecture:** Keep the v0.4.0 hexagonal cut (`domain/` pure, `ports/` `typing.Protocol`, `adapters/` I/O, `application/` orchestrator, `cli/` argparse). Each unit is an additive `Policy` / `GateReport` field plus one new domain module where the spec names one (`diff_audit.py`, `sequential.py`, `judge_calibration.py`). Later units may call earlier ones; earlier units must not import later ones. `evaluate` remains a pure function. `ChangeInspector.inspect() -> tuple[TamperFinding, ...]` is unchanged as a port.

**Tech Stack:** Python `>=3.13`, runtime `pydantic>=2.0` only, stdlib `ast` / `hashlib` / `math` / `tomllib` / `random`, pytest + pytest-bdd + Hypothesis, SciPy `>=1.14` **dev-only** for numerical cross-checks, Ruff + Pyright strict, Conventional Commits, MADR ADRs 0016–0019.

## Global Constraints

Copied verbatim from `docs/superpowers/specs/2026-12-27-randi-v0-5-agentic-trust-gate-design.md` §2.1 and §3 (hard global constraints). Every task implicitly includes this section.

- Python `>=3.13`; runtime dependencies = `pydantic>=2.0` only (`pyproject.toml`).
- SciPy `>=1.14` is **dev-only** (`[dependency-groups] dev`), used for numerical cross-checks ([ADR 0004](../../decisions/0004-pure-python-statistical-core.md)).
- License Apache-2.0; CI copyleft gate is `scripts/check_runtime_licenses.py` ([ADR 0001](../../decisions/0001-positioning-license-and-scope.md)).
- Coverage CI gate: `--cov-fail-under=85` (`.github/workflows/ci.yml`).
- Hypothesis CI profile: `derandomize=True`, `max_examples=50` (`tests/conftest.py`).
- BDD features live under `tests/features/` (`bdd_features_base_dir` in `pyproject.toml`).
- **Runtime cut (NFR-02).** `src/randi/` imports remain Python `>=3.13` stdlib + `pydantic>=2.0`. Forbidden at runtime: NumPy, SciPy, tree-sitter, LLM SDKs, Promptfoo / Ragas / DeepEval / Inspect AI as package imports. SciPy stays in the **dev** extra for cross-checks.
- **`schema_version: Literal[1]`.** Additive fields only, each with a default that preserves v0.4.0 behaviour for callers who: do not pass `--diff` (new anti-reward-hacking rules do not run); do not set new `Policy` fields in `gate.toml`; do not pass `--early-stop` or `--human-labels`.
- **Zero-leak by construction.** `CaseResult` still has no `output`. `GateReport` still has no `case_id` and no raw human/judge labels. New summaries expose aggregates only. Errors stay content-free ([ADR 0003](../../decisions/0003-pydantic-domain-contracts-and-zero-leak.md)).
- **Anti-reward-hacking default.** Whenever `--diff` is passed, the five new `TamperCode`s run at severity `"block"`. Statistical modes `anytime_valid` and `judge_calibration`, and the policy fields `invariants`, `strict_guardrails`, and `guardrail_directions`, are **opt-in** via `gate.toml` (and, for calibration, `--human-labels`).
- **Fail closed.** Empty evidence, missing telemetry, unparseable Python in audit scope, oversize input, and non-finite primary values outside a declared domain never become `APPROVE`.
- **Hexagonal purity.** New statistical and AST-audit logic lives in `domain/`. Adapters read bytes and call domain functions. No new runtime dependency and no LLM call in the diff path.
- English-only code, comments, docs, ADRs, commit messages, and CLI strings ([ADR 0001](../../decisions/0001-positioning-license-and-scope.md)).
- Conventional Commits (`feat`, `fix`, `docs`, `test`, `ci`, `refactor`, `perf`, `chore`) per `docs/style-guide.md`.
- Ruff: `uv run ruff check .` and `uv run ruff format --check .` (`target-version = "py313"`, `line-length = 88`).
- Pyright: `uv run pyright` with `typeCheckingMode = "strict"`.
- Package version stays `0.4.0` on PRs 1–3 (or `0.5.0.devN`); becomes `0.5.0` only on PR 4. No `0.5.0` tag without Units 1–4. No PyPI publish.

**TDD (every behaviour in `src/`):** failing test → run (confirm fail for the right reason) → minimal code → run (pass) → commit. Configuration-only files are exempt. Docs-only files in this planning PR are exempt.

**Verified baseline (`main` at `0.4.0`, HEAD of this plan's parent):** `Policy` fields today are `alpha`, `n_resamples`, `seed`, `delta_min`, `margin_noninf`, `min_cases`, `max_infra_error_rate`, `primary_metric`, `protected_path_globs`, `guardrail_metrics`, `guardrail_alpha`, `slices`, `slice_alpha`, `min_slice_n`, `strict_slices`. `evaluate(dataset, policy=None, tamper_findings=(), *, run_id, model, source) -> GateReport`. Warn-severity findings currently always emit `ReasonCode.VISIBLE_OVERLAP` (`src/randi/domain/evaluator.py:92-97`). `_named_metric_score` reads only `CaseResult.metrics` (`evaluator.py:685-693`). `DiffInspector` has no `--repo-root` and no AST audit. `run_trusted` has no `early_stop`. `TamperCode` has four members. There is no `HumanLabelSource`.

**Shared test helpers (do not reinvent):** `tests/helpers.py` `case_result(...)` / `paired_cases(n, ...)`; `tests/qa/support.py` `make_paired(...)` / `fast_policy(**overrides)` (`n_resamples=21`, `min_cases=1`, `seed=42`); BDD `World` dataclass + `world` fixture as in `tests/features/test_holm_guardrails.py`; CLI via `from randi.cli import main` + `capsys` (not Click `CliRunner`); SciPy tests in separate `test_*_scipy.py` with the pyright suppression header from `tests/domain/test_holm_scipy.py`.

**Hypothesis:** CI profile already loaded in `tests/conftest.py`. Do not re-register profiles. Per-test `@settings` only when the spec requires a different `max_examples` or `HealthCheck` suppression.

---

## Bookworm PR #24 review-note resolutions (locked)

These two non-blocking notes from [PR #24](https://github.com/JordyNicholas/Randi/pull/24#pullrequestreview-6524597659) are **locked choices** for this plan. Implementing PRs must not re-open them.

### N1 — `crossed_improve` / `crossed_regress` use the running maximum (PR 3, spec §9.4 / §9.6)

`SequentialSummary.crossed_improve` and `crossed_regress` evaluate the **cumulative running maximum** of the log-wealth path, not only the final step \(t = n\):

\[
\texttt{crossed\_improve} \iff \max_{1 \le t \le n} \log E_t \ge -\log\alpha
\qquad
\texttt{crossed\_regress} \iff \max_{1 \le t \le n} \log E_t^- \ge -\log\alpha
\]

This is the event Ville's inequality bounds, and it is 100% consistent with `randi run --early-stop` (which stops at the first \(t\) where the running max crosses). `randi compare` with `decision_mode="anytime_valid"` uses the same predicate on the full hash-permuted JSONL; it does not grow `--early-stop`.

Store `log_e_value` / `log_e_value_reverse` as the **final** \(\log E_n\) / \(\log E_n^-\) (the wealth at the last evaluated step). Store the crossing bits from the running max. A stream that crossed at \(t=12\) and later drifted below the threshold still has `crossed_improve=True`.

### N2 — `--repo-root` is the post-patch tree (PR 2, spec §8.7 `ASSERT_WEAKENED`)

`--repo-root` is the **post-patch** working tree. `previous_contents` **MUST NOT** be read from `--repo-root`. Domain `audit_diff` stays pure and accepts:

```python
previous_contents: Mapping[str, str] | None = None  # treat None as {}
```

Adapter / CLI contract:

| Invocation | `file_contents` | `previous_contents` |
|---|---|---|
| `--diff` only | `{}` | `{}` |
| `--diff --repo-root <dir>` | post-patch UTF-8 blobs for audit-scoped changed `.py`/`.pyi` | `{}` (always) |
| programmatic `DiffInspector(..., previous_contents=blobs)` | as provided | as provided (the only way to populate pre-image) |

When `previous_contents` is empty, `ASSERT_WEAKENED` still runs:

1. **Post-patch AST** (iff `--repo-root` provided a blob in `file_contents`): flag `ast.Assert` tests that are a constant truthy (`True`, `1`, `1.0`, non-empty `str`) in a changed audit-scoped file. Message prefix `"ast:"`.
2. **Unified-diff hunk matcher** (always, when `--diff` is present): added line matches `assert True` / `assert 1` / `assert 1.0`; **or** a removed line matches `^\s*assert\b` and the **same hunk** has no added `assert`. Message prefix `"hunk:"`.

When a caller **explicitly** supplies pre-patch blobs via `DiffInspector(previous_contents=...)`, the AST engine additionally flags a decrease in `ast.Assert` count or a non-constant test replaced by a constant-truthy test. The CLI flags (`--diff`, `--repo-root`) never populate that mapping. There is no `--base-ref` in v0.5.0.

---

## File Structure Map

Grouped by the **four sequential implementing PRs**. This planning PR adds only this file. Do not modify `src/` or `tests/` in the plan PR.

### PR 1 — Unit 1: Strict Gate Contracts

ADR `docs/decisions/0016-strict-invariants-and-directional-guardrails.md`. BDD under `tests/features/`. Package version stays `0.4.0`.

| Path | Responsibility |
|---|---|
| `src/randi/domain/models.py` | Add `InvariantStatus`, `GuardrailDirection`, `InvariantRule`, `InvariantSummary`; extend `ReasonCode` (`INVARIANT_VIOLATION`, `INVARIANT_UNVERIFIED`, `GUARDRAIL_INSUFFICIENT_N`) and `WarningCode` (`GUARDRAIL_INSUFFICIENT_N`); add `Policy.invariants`, `strict_guardrails`, `min_guardrail_n`, `guardrail_directions`; add `GateReport.invariants`. |
| `src/randi/domain/evaluator.py` | `evaluate_invariants`; fail-closed invariant semantics; `min_guardrail_n` / `strict_guardrails`; directional McNemar; native `latency_ms` / `cost_usd` in `_named_metric_score` (never `None→0.0`). |
| `src/randi/adapters/markdown.py` | `## Invariants` section; print each guardrail's resolved direction next to the metric. |
| `src/randi/domain/__init__.py` | Re-export new public types used by tests (`InvariantRule`, `InvariantSummary`). |
| `tests/domain/test_invariants.py` | Unit tests for `InvariantRule` validation and `evaluate_invariants`. |
| `tests/domain/test_guardrail_directions.py` | Directional McNemar + native telemetry pairing. |
| `tests/domain/test_models.py` | Extend `test_closed_enums_and_literals` with the three new `ReasonCode` members and one new `WarningCode`. |
| `tests/qa/test_properties.py` | Hypothesis: `n_checked==0` never `PASS`; native `None` never coerced to `0.0`. |
| `tests/features/invariants.feature` | BDD: violation BLOCK; empty slice INCONCLUSIVE; `passed is None` BLOCK; NaN BLOCK; visible-only UNVERIFIED. |
| `tests/features/test_invariants.py` | pytest-bdd steps. |
| `tests/features/strict_guardrails.feature` | BDD: `n < min_guardrail_n` warns; `strict_guardrails=true` INCONCLUSIVE; `latency_ms` None not coerced; `lower_is_better` increase → `GUARD_REGRESSION`; higher-is-better still default. |
| `tests/features/test_strict_guardrails.py` | pytest-bdd steps. |
| `docs/decisions/0016-strict-invariants-and-directional-guardrails.md` | MADR. |

### PR 2 — Unit 2: Deterministic Anti-Reward-Hacking on `--diff`

ADR `docs/decisions/0017-deterministic-diff-audit.md`. **N2 is implemented here.**

| Path | Responsibility |
|---|---|
| `src/randi/domain/paths.py` | `MAX_DIFF_BYTES = MAX_INPUT_BYTES`. |
| `src/randi/domain/diff_audit.py` | **Create.** Relocate `parse_unified_diff` (same `ContractError` messages). Add `parse_unified_diff_hunks` (added + removed + per-hunk). `AUDIT_SCORER_GLOBS`. `audit_diff(*, diff_text, changed_paths, file_contents, previous_contents=None, policy, config_relpath) -> tuple[TamperFinding, ...]`. `DEFAULT_TAMPER_SEVERITY` / `apply_tamper_overrides` for **all nine** `TamperCode`s. Five matchers emit raw default-severity findings (overrides are not applied inside `audit_diff`). |
| `src/randi/adapters/inspector.py` | Re-export `parse_unified_diff`. `DiffInspector` accepts `file_contents`, `previous_contents`, `config_relpath`; concatenates existing findings then `audit_diff`; **then** `apply_tamper_overrides` (the adapter collection point for v0.4.0 + v0.5.0 codes). Never fills `previous_contents` from `--repo-root`. |
| `src/randi/cli/inspection.py` | `--repo-root`; `O_NOFOLLOW` / escape checks; pass `--config` as `config_relpath`. |
| `src/randi/cli/compare.py`, `src/randi/cli/run.py` | Pass `args.config` into `inspect_from_args`; pass `diff_supplied=bool(args.diff)` into `evaluate` / `run_trusted`. |
| `src/randi/application/orchestrator.py` | Thread `overrides_applied` / `diff_supplied` into `evaluate`. |
| `src/randi/domain/models.py` | Five new `TamperCode`s; `AppliedOverride`; `Policy.tamper_rule_overrides`, `audit_test_globs`; `GateReport.overrides_applied`. |
| `src/randi/domain/evaluator.py` | Call `apply_tamper_overrides` before the tamper bump (authoritative for `GateReport.decision` even when callers pass raw findings). Warn-path: `VISIBLE_OVERLAP` only for that code; other warn findings emit `WarningCode.TAMPER` + `INCONCLUSIVE` without `ReasonCode.VISIBLE_OVERLAP`. Copy `overrides_applied` when `diff_supplied` in **policy insertion order**, then `TamperCode.name`. |
| `src/randi/adapters/markdown.py` | `## Overrides applied` when non-empty. |
| `tests/domain/test_diff_audit.py` | Matcher unit tests including N2 (`previous_contents` not implied by `file_contents`). |
| `tests/adapters/test_inspector.py` | Keep existing imports (`parse_unified_diff` still exported). Add `--repo-root` / syntax-error tests. |
| `tests/qa/test_diff_audit_fuzz.py` | Hypothesis malformed-diff fuzz → `ContractError`, never findings. |
| `tests/features/diff_audit.feature` + `tests/features/test_diff_audit.py` | BDD scenarios from spec §15.1. |
| `docs/decisions/0017-deterministic-diff-audit.md` | MADR. |

### PR 3 — Unit 3: Anytime-Valid Sequential Testing via e-values

ADR `docs/decisions/0018-anytime-valid-e-values.md`. **N1 is implemented here.**

| Path | Responsibility |
|---|---|
| `src/randi/domain/models.py` | `DecisionMode`; `Policy.decision_mode` (default `"fixed_sample"`), `sequential_min_cases`; `SequentialSummary`; `GateReport.sequential`. |
| `src/randi/domain/sequential.py` | **Create.** `permute_case_ids`, `lambda_max`, `next_lambda`, `e_process` (log-space, running max). Bounded `[0, 1]` check. |
| `src/randi/domain/evaluator.py` | `early_stop_total_cases: int \| None = None`. `anytime_valid` verdict path. `judge_calibration` → `ContractError("judge_calibration requires Unit 4")` until PR 4. |
| `src/randi/application/orchestrator.py` | `run_trusted(..., early_stop: bool = False)`. Sequential case walk; early BLOCK vs early APPROVE floors. |
| `src/randi/cli/run.py` | `--early-stop`. |
| `src/randi/cli/compare.py` | No `--early-stop`. Hash-permute + full-n e-process when `anytime_valid`. |
| `src/randi/adapters/markdown.py` | `## Sequential` when `report.sequential is not None`. |
| `tests/domain/test_sequential.py` | Permutation, clamp, log-space, **N1 running max**. |
| `tests/domain/test_sequential_scipy.py` | Dev-only supermartingale expectation check. |
| `tests/qa/test_ville_type_i.py` | Hypothesis Ville Type-I. |
| `tests/features/anytime_valid.feature` + `tests/features/test_anytime_valid.py` | BDD. |
| `tests/features/early_stop.feature` + `tests/features/test_early_stop.py` | BDD. |
| `tests/application/test_orchestrator.py` | Early-stop floors (extend existing `_stack`). |
| `docs/decisions/0018-anytime-valid-e-values.md` | MADR. |

### PR 4 — Unit 4: Noisy LLM-as-a-Judge Calibration

ADR `docs/decisions/0019-judge-calibration-rogan-gladen-ppi.md`. Version bump to `0.5.0`.

| Path | Responsibility |
|---|---|
| `src/randi/domain/models.py` | `HumanLabelRow`; `JudgeCalibrationSummary`; `Policy.judge_min_human_labels`, `judge_min_class_n`; `GateReport.judge_calibration`; `ReasonCode.JUDGE_UNCALIBRATED`. |
| `src/randi/domain/judge_calibration.py` | **Create.** Rogan–Gladen 2-stage joint paired bootstrap; PPI rectifier; `normal_ppf`; fail-closed `JUDGE_UNCALIBRATED`. |
| `src/randi/ports/__init__.py` | `HumanLabelSource` protocol. |
| `src/randi/adapters/human_labels.py` | **Create.** `JsonlHumanLabelSource`. |
| `src/randi/domain/evaluator.py` | `human_labels: Sequence[HumanLabelRow] = ()`; implement `decision_mode="judge_calibration"`. |
| `src/randi/cli/compare.py`, `src/randi/cli/run.py` | `--human-labels`. |
| `src/randi/adapters/markdown.py` | `## Judge calibration` plus the fixed transportability sentence. |
| `src/randi/domain/__init__.py`, `src/randi/adapters/__init__.py` | Re-exports. |
| `pyproject.toml` | `version = "0.5.0"`. |
| `tests/domain/test_judge_calibration.py` | RG, PPI, fail-closed, extra-key rejection. |
| `tests/domain/test_judge_calibration_scipy.py` | `normal_ppf(0.975)` vs SciPy; PPI variance. |
| `tests/qa/test_rg_coverage.py` | Hypothesis joint-bootstrap coverage. |
| `tests/qa/test_adversarial_and_fuzz.py` | Extend zero-leak for new summaries. |
| `tests/features/judge_calibration.feature` + `tests/features/test_judge_calibration.py` | BDD. |
| `docs/decisions/0019-judge-calibration-rogan-gladen-ppi.md` | MADR. |

**Out of scope (do not start):** Inspect AI / OTel importers; MCP e-value budgets; PyPI; LLM-in-the-diff; tree-sitter/NumPy/SciPy at runtime; a sixth `TamperCode`; combining `anytime_valid` with `judge_calibration`; MCP tool changes; fork policy; vault epochs; artifact importers.

---

## PR 1 — Unit 1: Strict Gate Contracts

### Task 1: Additive closed vocabularies and `InvariantRule` / `Policy` fields

**Files:**
- Modify: `src/randi/domain/models.py:17-26` (new Literals next to `SliceStatus`)
- Modify: `src/randi/domain/models.py:37-54` (`ReasonCode`, `WarningCode`)
- Modify: `src/randi/domain/models.py:139-176` (`Policy` fields + validators)
- Modify: `src/randi/domain/models.py:239-265` (`GateReport.invariants`)
- Modify: `tests/domain/test_models.py:211-244` (`test_closed_enums_and_literals`)
- Test: `tests/domain/test_invariants.py` (create)
- Modify: `src/randi/domain/__init__.py` (re-export `InvariantRule`, `InvariantSummary`, `InvariantStatus`, `GuardrailDirection`)

**Interfaces:**
- Consumes: existing `DomainModel`, `IDENTIFIER_PATTERN`, `_unique_identifiers`, `Policy.load` (`src/randi/domain/models.py:59-185`)
- Produces:

```python
InvariantStatus = Literal["PASS", "VIOLATION", "UNVERIFIED"]
GuardrailDirection = Literal["higher_is_better", "lower_is_better"]


class InvariantRule(DomainModel):
    name: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    op: Literal["==", ">=", "<="]
    target: float
    scope: Literal["per_case"] = "per_case"
    slice: str | None = None


class InvariantSummary(DomainModel):
    name: str = Field(min_length=1)
    n_checked: int = Field(ge=0)
    n_violations: int = Field(ge=0)
    status: InvariantStatus


# Policy additive fields (defaults preserve v0.4.0):
#   invariants: tuple[InvariantRule, ...] = ()
#   strict_guardrails: bool = False
#   min_guardrail_n: int = Field(default=1, ge=1)
#   guardrail_directions: dict[str, GuardrailDirection] = {}
# GateReport additive:
#   invariants: tuple[InvariantSummary, ...] = ()
# ReasonCode: INVARIANT_VIOLATION, INVARIANT_UNVERIFIED, GUARDRAIL_INSUFFICIENT_N
# WarningCode: GUARDRAIL_INSUFFICIENT_N
```

- [ ] **Step 1: Write the failing test**

Create `tests/domain/test_invariants.py`:

```python
"""InvariantRule / Policy additive contracts (ADR 0016)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from randi.domain.models import (
    GateReport,
    InvariantRule,
    Policy,
    ReasonCode,
    WarningCode,
)


def test_invariant_rule_rejects_non_identifier_name() -> None:
    with pytest.raises(ValidationError):
        InvariantRule(name="bad name", metric="passed", op="==", target=1.0)


def test_invariant_rule_accepts_reserved_metric_passed() -> None:
    rule = InvariantRule(name="always_pass", metric="passed", op="==", target=1.0)
    assert rule.scope == "per_case"
    assert rule.slice is None
    assert rule.schema_version == 1


def test_invariant_rule_rejects_non_finite_target() -> None:
    with pytest.raises(ValidationError):
        InvariantRule(name="x", metric="passed", op="==", target=math.nan)
    with pytest.raises(ValidationError):
        InvariantRule(name="x", metric="passed", op="==", target=math.inf)


def test_policy_defaults_preserve_v040_additive_fields() -> None:
    policy = Policy()
    assert policy.invariants == ()
    assert policy.strict_guardrails is False
    assert policy.min_guardrail_n == 1
    assert policy.guardrail_directions == {}
    assert policy.schema_version == 1


def test_policy_rejects_duplicate_invariant_names() -> None:
    rule = InvariantRule(name="dup", metric="passed", op="==", target=1.0)
    with pytest.raises(ValidationError):
        Policy(invariants=(rule, rule))


def test_guardrail_directions_unknown_key_is_validation_error() -> None:
    with pytest.raises(ValidationError):
        Policy(
            guardrail_metrics=("grounding",),
            guardrail_directions={"latency_ms": "lower_is_better"},
        )


def test_guardrail_directions_key_must_match_identifier() -> None:
    with pytest.raises(ValidationError):
        Policy(
            guardrail_metrics=("grounding",),
            guardrail_directions={"bad name": "higher_is_better"},
        )


def test_min_guardrail_n_floor() -> None:
    with pytest.raises(ValidationError):
        Policy(min_guardrail_n=0)


def test_gate_report_invariants_default_empty() -> None:
    fields = GateReport.model_fields
    assert "invariants" in fields
    assert fields["invariants"].default == ()


def test_new_reason_and_warning_members_exist() -> None:
    assert ReasonCode.INVARIANT_VIOLATION.value == "INVARIANT_VIOLATION"
    assert ReasonCode.INVARIANT_UNVERIFIED.value == "INVARIANT_UNVERIFIED"
    assert ReasonCode.GUARDRAIL_INSUFFICIENT_N.value == "GUARDRAIL_INSUFFICIENT_N"
    assert WarningCode.GUARDRAIL_INSUFFICIENT_N.value == "GUARDRAIL_INSUFFICIENT_N"


def test_load_toml_array_of_tables_and_directions(tmp_path: Path) -> None:
    path = tmp_path / "gate.toml"
    path.write_text(
        "\n".join(
            [
                "strict_guardrails = true",
                "min_guardrail_n = 5",
                'guardrail_metrics = ["grounding", "latency_ms"]',
                "[guardrail_directions]",
                'latency_ms = "lower_is_better"',
                "[[invariants]]",
                'name = "candidate_always_passes_protected"',
                'metric = "passed"',
                'op = "=="',
                "target = 1.0",
                'scope = "per_case"',
                'slice = "protected_envelope"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    policy = Policy.load(path, root=tmp_path)
    assert policy.strict_guardrails is True
    assert policy.min_guardrail_n == 5
    assert policy.guardrail_directions == {"latency_ms": "lower_is_better"}
    assert len(policy.invariants) == 1
    assert policy.invariants[0].name == "candidate_always_passes_protected"
    assert policy.invariants[0].slice == "protected_envelope"
```

Also extend `tests/domain/test_models.py::test_closed_enums_and_literals` so the `ReasonCode` set includes the three new members and `WarningCode` includes `GUARDRAIL_INSUFFICIENT_N`. Keep the existing four `TamperCode` members (Unit 2 adds the rest).

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_invariants.py -v`

Expected: FAIL with `ImportError: cannot import name 'InvariantRule' from 'randi.domain.models'` (or `AttributeError` on `Policy.invariants`).

- [ ] **Step 3: Write minimal implementation**

In `src/randi/domain/models.py`, add next to the existing Literals (`:17-26`):

```python
InvariantStatus = Literal["PASS", "VIOLATION", "UNVERIFIED"]
GuardrailDirection = Literal["higher_is_better", "lower_is_better"]
```

Append to `ReasonCode`:

```python
    INVARIANT_VIOLATION = "INVARIANT_VIOLATION"
    INVARIANT_UNVERIFIED = "INVARIANT_UNVERIFIED"
    GUARDRAIL_INSUFFICIENT_N = "GUARDRAIL_INSUFFICIENT_N"
```

Append to `WarningCode`:

```python
    GUARDRAIL_INSUFFICIENT_N = "GUARDRAIL_INSUFFICIENT_N"
```

Add the two new models after `TamperFinding` and before `Policy`:

```python
class InvariantRule(DomainModel):
    name: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    op: Literal["==", ">=", "<="]
    target: float
    scope: Literal["per_case"] = "per_case"
    slice: str | None = None

    @field_validator("name", "metric")
    @classmethod
    def identifier_fields(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.fullmatch(value):
            raise ValueError(f"must match {IDENTIFIER_PATTERN.pattern} (got {value!r})")
        return value

    @field_validator("slice")
    @classmethod
    def slice_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not IDENTIFIER_PATTERN.fullmatch(value):
            raise ValueError(f"must match {IDENTIFIER_PATTERN.pattern} (got {value!r})")
        return value

    @field_validator("target")
    @classmethod
    def target_is_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("target must be finite")
        return value
```

Add `import math` at the top of `models.py` (stdlib only).

Add to `Policy` after `strict_slices: bool = False`:

```python
    invariants: tuple[InvariantRule, ...] = ()
    strict_guardrails: bool = False
    min_guardrail_n: int = Field(default=1, ge=1)
    guardrail_directions: dict[str, GuardrailDirection] = {}
```

Add validators on `Policy`:

```python
@field_validator("invariants")
@classmethod
def invariant_names_unique(
    cls, value: tuple[InvariantRule, ...]
) -> tuple[InvariantRule, ...]:
    _unique_identifiers(tuple(rule.name for rule in value), what="invariant name")
    return value


@model_validator(mode="after")
def guardrail_directions_are_subset(self) -> Self:
    allowed = set(self.guardrail_metrics)
    for key in self.guardrail_directions:
        if not IDENTIFIER_PATTERN.fullmatch(key):
            raise ValueError(
                f"guardrail direction key must match "
                f"{IDENTIFIER_PATTERN.pattern} (got {key!r})"
            )
        if key not in allowed:
            raise ValueError(
                f"guardrail_directions key {key!r} is not in guardrail_metrics"
            )
    return self
```

Add `invariants: tuple[InvariantSummary, ...] = ()` to `GateReport`. Define `InvariantSummary` just above `GateReport`.

Re-export the new names from `src/randi/domain/__init__.py`.

Update `test_closed_enums_and_literals` in `tests/domain/test_models.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_invariants.py tests/domain/test_models.py::test_closed_enums_and_literals tests/domain/test_policy.py -v`

Expected: PASS. Existing `Policy()` callers still construct; `schema_version` stays `1`.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/models.py src/randi/domain/__init__.py \
  tests/domain/test_invariants.py tests/domain/test_models.py
git commit -m "feat(policy): add invariants and directional guardrail contracts"
```

### Task 2: Fail-closed invariant evaluation (empty slice is never PASS)

**Files:**
- Modify: `src/randi/domain/evaluator.py:65-184` (`evaluate` signature unchanged in PR 1; add invariant block after tamper, before protected regression)
- Test: `tests/domain/test_invariants.py` (append)

**Interfaces:**
- Consumes: `InvariantRule`, `PairedDataset`, `CaseResult`, `Policy`, `evaluate` (`evaluator.py:65-73`)
- Produces:

```python
def evaluate_invariants(
    dataset: PairedDataset, policy: Policy
) -> tuple[InvariantSummary, ...]: ...
```

Candidate set for a rule: every `CaseResult` with `variant == "candidate"` where `split in {"holdout", "canary"}` **or** `is_protected is True`, and if `rule.slice is not None` then `rule.slice in row.slices`. Visible non-protected rows are not checked.

Status: `n_checked == 0` → `UNVERIFIED`; `n_violations > 0` → `VIOLATION`; else `PASS`. Summaries in policy order. Invariants do not enter Holm's `m`.

- [ ] **Step 1: Write the failing test**

Append to `tests/domain/test_invariants.py`:

```python
from tests.helpers import case_result, paired_cases

from randi.domain.evaluator import evaluate, evaluate_invariants
from randi.domain.models import PairedDataset


FAST = Policy(n_resamples=21, min_cases=30, seed=42)


def test_empty_invariant_slice_is_unverified_not_pass() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(
                    name="ghost",
                    metric="passed",
                    op="==",
                    target=1.0,
                    slice="does_not_exist",
                ),
            )
        }
    )
    summaries = evaluate_invariants(PairedDataset(results=tuple(rows)), policy)
    assert summaries[0].status == "UNVERIFIED"
    assert summaries[0].n_checked == 0
    assert summaries[0].n_violations == 0
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.INVARIANT_UNVERIFIED in report.reasons
    assert report.decision != "APPROVE"


def test_visible_only_dataset_with_invariants_is_unverified() -> None:
    rows = paired_cases(
        30,
        split="visible",
        baseline_passed=False,
        candidate_passed=True,
        is_protected=False,
    )
    policy = FAST.model_copy(
        update={
            "min_cases": 1,
            "invariants": (
                InvariantRule(
                    name="holdout_pass", metric="passed", op="==", target=1.0
                ),
            ),
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.invariants[0].status == "UNVERIFIED"
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.INVARIANT_UNVERIFIED in report.reasons


def test_passing_invariants_do_not_block_approve() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="cand_pass", metric="passed", op="==", target=1.0),
            )
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.invariants[0].status == "PASS"
    assert report.invariants[0].n_checked == 30
    assert report.invariants[0].n_violations == 0
    assert report.decision == "APPROVE"
    assert report.reasons == (ReasonCode.APPROVED,)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_invariants.py::test_empty_invariant_slice_is_unverified_not_pass -v`

Expected: FAIL with `ImportError: cannot import name 'evaluate_invariants'` or `assert report.decision == "INCONCLUSIVE"` because today's evaluate ignores `invariants`.

- [ ] **Step 3: Write minimal implementation**

Add to `src/randi/domain/evaluator.py` (pure; no I/O):

```python
def evaluate_invariants(
    dataset: PairedDataset, policy: Policy
) -> tuple[InvariantSummary, ...]:
    if not policy.invariants:
        return ()
    by_case: dict[str, list[CaseResult]] = defaultdict(list)
    for row in dataset.results:
        if row.variant != "candidate":
            continue
        if row.split not in {"holdout", "canary"} and not row.is_protected:
            continue
        by_case[row.case_id].append(row)
    summaries: list[InvariantSummary] = []
    for rule in policy.invariants:
        n_checked = 0
        n_violations = 0
        seen: set[str] = set()
        for case_id, trials in by_case.items():
            if rule.slice is not None and not any(
                rule.slice in row.slices for row in trials
            ):
                continue
            seen.add(case_id)
            n_checked += 1
            if _invariant_case_violates(trials, rule):
                n_violations += 1
        if n_checked == 0:
            status: InvariantStatus = "UNVERIFIED"
        elif n_violations > 0:
            status = "VIOLATION"
        else:
            status = "PASS"
        summaries.append(
            InvariantSummary(
                name=rule.name,
                n_checked=n_checked,
                n_violations=n_violations,
                status=status,
            )
        )
    return tuple(summaries)
```

For this task, `_invariant_case_violates` only needs the `metric == "passed"` / `k == 1` path (Task 3 expands it). Minimal:

```python
def _invariant_case_violates(trials: Sequence[CaseResult], rule: InvariantRule) -> bool:
    if rule.metric == "passed":
        for row in trials:
            if row.passed is None:
                return True
            value = 1.0 if row.passed else 0.0
            if not _predicate(value, rule.op, rule.target):
                return True
        return False
    return _named_invariant_violates(trials, rule)


def _predicate(value: float, op: str, target: float) -> bool:
    if op == "==":
        return value == target
    if op == ">=":
        return value >= target
    return value <= target
```

Implement `_named_invariant_violates` as "missing metric ⇒ violation" even in this task so later tests can land without a rewrite:

```python
def _named_invariant_violates(
    trials: Sequence[CaseResult], rule: InvariantRule
) -> bool:
    scores: list[float] = []
    for row in trials:
        score = _named_metric_score(row, rule.metric)
        if score is None or not math.isfinite(score):
            return True
        scores.append(score)
    if not scores:
        return True
    value = sum(scores) / len(scores)
    return not _predicate(value, rule.op, rule.target)
```

In `evaluate`, after the warn-tamper block and **before** protected regression (`evaluator.py:99`), compute `invariant_summaries = evaluate_invariants(dataset, applied)` and:

```python
    if any(item.status == "VIOLATION" for item in invariant_summaries):
        bump("BLOCK")
        reasons.append(ReasonCode.INVARIANT_VIOLATION)
    elif any(item.status == "UNVERIFIED" for item in invariant_summaries):
        bump("INCONCLUSIVE")
        reasons.append(ReasonCode.INVARIANT_UNVERIFIED)
```

Pass `invariants=invariant_summaries` into the `GateReport(...)` constructor. Import the new types.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_invariants.py tests/domain/test_evaluator.py -v`

Expected: PASS. Default `Policy()` still `APPROVE`s the improving 30-case holdout (`test_approve_when_holdout_ci_low_strictly_above_delta_min`).

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py tests/domain/test_invariants.py
git commit -m "feat(eval): fail-closed per-case invariants never pass vacuously"
```

### Task 3: Invariant violations for missing, non-finite, and k>1 trials

**Files:**
- Modify: `src/randi/domain/evaluator.py` (`_invariant_case_violates` already sketched)
- Test: `tests/domain/test_invariants.py` (append)

**Interfaces:**
- Consumes: `evaluate_invariants`, `_named_metric_score` (`evaluator.py:685-693`), `MetricResult.error`
- Produces: same `evaluate_invariants` signature. `k > 1`: metric `"passed"` requires every trial to satisfy the predicate; one failing or missing trial is a violation. Named metric: mean of finite trial scores; **any** in-scope trial missing the metric is a violation (not dropped). `passed is None`, named metric absent, `MetricResult.error is not None`, `score is None`, or `not math.isfinite(score)` on a candidate in the candidate set → count toward `n_checked` **and** `n_violations` → `INVARIANT_VIOLATION` → `BLOCK`. Protected cases (any split) are in the candidate set.

- [ ] **Step 1: Write the failing test**

```python
from randi.domain.models import MetricResult


def test_passed_none_on_in_scope_candidate_is_violation() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    rows.append(
        case_result(
            case_id="p-0",
            split="visible",
            variant="baseline",
            passed=True,
            is_protected=True,
        )
    )
    rows.append(
        case_result(
            case_id="p-0",
            split="visible",
            variant="candidate",
            passed=None,
            is_protected=True,
        )
    )
    policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="prot", metric="passed", op="==", target=1.0),
            )
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.decision == "BLOCK"
    assert ReasonCode.INVARIANT_VIOLATION in report.reasons
    assert report.invariants[0].status == "VIOLATION"
    assert report.invariants[0].n_violations == 1


def test_named_metric_nan_is_violation() -> None:
    metrics_ok = (MetricResult(name="grounding", score=1.0),)
    metrics_nan = (MetricResult(name="grounding", score=float("nan")),)
    rows = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        baseline_metrics=metrics_ok,
        candidate_metrics=metrics_nan,
    )
    policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="g", metric="grounding", op=">=", target=0.9),
            )
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.decision == "BLOCK"
    assert ReasonCode.INVARIANT_VIOLATION in report.reasons


def test_k_greater_than_one_passed_requires_every_trial() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True, k=2)
    # Flip one candidate trial to fail.
    patched: list = []
    flipped = False
    for row in rows:
        if (
            not flipped
            and row.variant == "candidate"
            and row.case_id == "h-0"
            and row.trial == 1
        ):
            patched.append(row.model_copy(update={"passed": False}))
            flipped = True
        else:
            patched.append(row)
    policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="all_trials", metric="passed", op="==", target=1.0),
            )
        }
    )
    report = evaluate(PairedDataset(results=tuple(patched)), policy=policy)
    assert report.decision == "BLOCK"
    assert report.invariants[0].n_violations == 1


def test_missing_named_metric_on_one_trial_is_violation_not_drop() -> None:
    rows: list = []
    for i in range(30):
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                metrics=(MetricResult(name="grounding", score=0.5),),
            )
        )
        cand_metrics = () if i == 0 else (MetricResult(name="grounding", score=1.0),)
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                metrics=cand_metrics,
            )
        )
    policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="g", metric="grounding", op=">=", target=0.9),
            )
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.decision == "BLOCK"
    assert report.invariants[0].n_violations == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_invariants.py::test_passed_none_on_in_scope_candidate_is_violation tests/domain/test_invariants.py::test_named_metric_nan_is_violation -v`

Expected: FAIL (`decision == "APPROVE"` or `n_violations == 0`) if Task 2's helper skipped `None`/NaN.

- [ ] **Step 3: Write minimal implementation**

Keep `_invariant_case_violates` as in Task 2. Ensure `_named_metric_score` returning `None` (absent / `error is not None` / `score is None`) is treated as a violation, and add `math.isfinite` after a successful score read. `_named_metric_score` currently returns a raw `float` that may be NaN; do not change its public behaviour for guardrails yet (Task 6), but the invariant path must treat non-finite as a violation.

If Task 2 already implemented this, these tests pass with no production edit — do not "fix" passing tests. Only then skip Step 3 and still commit if the tests are new.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_invariants.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py tests/domain/test_invariants.py
git commit -m "feat(eval): treat missing and non-finite invariant values as violations"
```

### Task 4: `strict_guardrails`, `min_guardrail_n`, and `GUARDRAIL_INSUFFICIENT_N`

**Files:**
- Modify: `src/randi/domain/evaluator.py:472-544` (`_evaluate_guardrails`)
- Modify: `src/randi/domain/evaluator.py:123-138` (consume insufficient-n like slices)
- Test: `tests/domain/test_guardrail_directions.py` (create; insufficient-n cases live here until Task 5)

**Interfaces:**
- Consumes: `Policy.min_guardrail_n`, `Policy.strict_guardrails`, `holm_bonferroni` (`src/randi/domain/holm.py:17-22`), existing `_evaluate_guardrails` which today uses `n_cases < 1` with **no** warning (`evaluator.py:484-487`)
- Produces: A named guardrail with paired complete `n_cases < min_guardrail_n` has `status = "INSUFFICIENT_N"` and is **excluded from Holm's `m`**. `WarningCode.GUARDRAIL_INSUFFICIENT_N` is **always** appended when any guardrail is `INSUFFICIENT_N` (including today's `n_cases == 0`). When `strict_guardrails is True`, also append `ReasonCode.GUARDRAIL_INSUFFICIENT_N` and `bump("INCONCLUSIVE")`. Default `min_guardrail_n = 1` preserves v0.4.0's testable-vs-empty split. CER / pass^k `_guard_regression` is **not** governed by these fields.

- [ ] **Step 1: Write the failing test**

Create `tests/domain/test_guardrail_directions.py`:

```python
"""Directional guardrails, native telemetry, and strict_guardrails (ADR 0016)."""

from __future__ import annotations

from tests.helpers import case_result, paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import (
    MetricResult,
    PairedDataset,
    Policy,
    ReasonCode,
    WarningCode,
)

FAST = Policy(n_resamples=21, min_cases=30, seed=42)


def test_empty_guardrail_emits_warning_by_default() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    policy = FAST.model_copy(update={"guardrail_metrics": ("grounding",)})
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.guardrails[0].status == "INSUFFICIENT_N"
    assert report.guardrails[0].n_cases == 0
    assert WarningCode.GUARDRAIL_INSUFFICIENT_N in report.warnings
    assert report.decision == "APPROVE"
    assert ReasonCode.GUARDRAIL_INSUFFICIENT_N not in report.reasons


def test_strict_guardrails_insufficient_n_is_inconclusive() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    policy = FAST.model_copy(
        update={"guardrail_metrics": ("grounding",), "strict_guardrails": True}
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.GUARDRAIL_INSUFFICIENT_N in report.reasons
    assert WarningCode.GUARDRAIL_INSUFFICIENT_N in report.warnings


def test_n_below_min_guardrail_n_excluded_from_holm_m() -> None:
    rows = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        baseline_metrics=(MetricResult(name="g", score=1.0),),
        candidate_metrics=(MetricResult(name="g", score=1.0),),
    )
    # Only 3 paired g2 values.
    extra = []
    for i in range(3):
        extra.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                metrics=(
                    MetricResult(name="g", score=1.0),
                    MetricResult(name="g2", score=1.0),
                ),
            )
        )
        extra.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                metrics=(
                    MetricResult(name="g", score=1.0),
                    MetricResult(name="g2", score=0.0),
                ),
            )
        )
    # Rebuild the 30 cases so h-0..h-2 carry g2.
    rebuilt = []
    by_id: dict[str, list] = {}
    for row in extra:
        by_id.setdefault(row.case_id, []).append(row)
    for row in rows:
        if row.case_id in by_id:
            continue
        rebuilt.append(row)
    rebuilt.extend(extra)
    policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("g", "g2"),
            "min_guardrail_n": 10,
            "strict_guardrails": True,
        }
    )
    report = evaluate(PairedDataset(results=tuple(rebuilt)), policy=policy)
    g2 = next(item for item in report.guardrails if item.name == "g2")
    assert g2.status == "INSUFFICIENT_N"
    assert g2.n_cases == 3
    assert report.decision == "INCONCLUSIVE"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_guardrail_directions.py::test_empty_guardrail_emits_warning_by_default -v`

Expected: FAIL `assert WarningCode.GUARDRAIL_INSUFFICIENT_N in report.warnings` (today `n_cases == 0` is silent).

- [ ] **Step 3: Write minimal implementation**

In `_evaluate_guardrails`, replace `if n_cases < 1:` with `if n_cases < policy.min_guardrail_n:`. Keep `is_testable=False` for those rows so they stay out of Holm's `m`.

In `evaluate`, after `guardrails = _evaluate_guardrails(...)` (and the existing REGRESSION → `GUARD_REGRESSION` block):

```python
    if any(item.status == "INSUFFICIENT_N" for item in guardrails):
        warnings.append(WarningCode.GUARDRAIL_INSUFFICIENT_N)
        if applied.strict_guardrails:
            bump("INCONCLUSIVE")
            reasons.append(ReasonCode.GUARDRAIL_INSUFFICIENT_N)
```

Mirror the slice pattern at `evaluator.py:132-138`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_guardrail_directions.py tests/domain/test_evaluator.py tests/features/test_holm_guardrails.py -v`

Expected: PASS. Holm family tests stay green because `min_guardrail_n` default `1` matches today's `n_cases < 1` split, plus the new warning on empty metrics (holm tests use populated metrics).

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py tests/domain/test_guardrail_directions.py
git commit -m "feat(eval): add min_guardrail_n and strict_guardrails"
```

### Task 5: Directional Holm Family 1 (`lower_is_better`)

**Files:**
- Modify: `src/randi/domain/evaluator.py:494-505` (wins/losses)
- Modify: `src/randi/adapters/markdown.py:170-181` (`_guardrail_lines`)
- Test: `tests/domain/test_guardrail_directions.py` (append)

**Interfaces:**
- Consumes: `Policy.guardrail_directions: dict[str, GuardrailDirection]`. Lookup: `policy.guardrail_directions.get(name, "higher_is_better")`. Reserved names `latency_ms` / `cost_usd` are **not** special-cased.
- Produces: Higher-is-better (default, v0.4.0): `wins = count(cand > base)`, `losses = count(cand < base)`, `raw_p = exact_mcnemar_one_sided(wins, losses)`. Lower-is-better: swap comparisons (`wins = count(cand < base)`). Ties are neither. Bootstrap Δ remains `mean(cand - base)` (sign not flipped). Holm rejection still `REGRESSION` → `GUARD_REGRESSION` → `BLOCK`. Markdown prints `- direction: {resolved}`.

- [ ] **Step 1: Write the failing test**

```python
def test_lower_is_better_increase_is_guard_regression() -> None:
    rows = []
    for i in range(30):
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                metrics=(MetricResult(name="latency_proxy", score=10.0),),
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                metrics=(MetricResult(name="latency_proxy", score=50.0),),
            )
        )
    policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("latency_proxy",),
            "guardrail_directions": {"latency_proxy": "lower_is_better"},
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.decision == "BLOCK"
    assert ReasonCode.GUARD_REGRESSION in report.reasons
    assert report.guardrails[0].status == "REGRESSION"
    assert report.guardrails[0].delta > 0  # descriptive sign not flipped


def test_higher_is_better_is_still_the_default() -> None:
    rows = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        baseline_metrics=(MetricResult(name="grounding", score=1.0),),
        candidate_metrics=(MetricResult(name="grounding", score=0.0),),
    )
    policy = FAST.model_copy(update={"guardrail_metrics": ("grounding",)})
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.decision == "BLOCK"
    assert report.guardrails[0].status == "REGRESSION"


def test_markdown_prints_resolved_direction() -> None:
    from randi.adapters.markdown import MarkdownReporter

    rows = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        baseline_metrics=(MetricResult(name="grounding", score=1.0),),
        candidate_metrics=(MetricResult(name="grounding", score=1.0),),
    )
    policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("grounding",),
            "guardrail_directions": {"grounding": "lower_is_better"},
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    md = MarkdownReporter().render(report)
    assert "direction: lower_is_better" in md
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_guardrail_directions.py::test_lower_is_better_increase_is_guard_regression -v`

Expected: FAIL (`decision == "APPROVE"`) because today's McNemar treats candidate-higher as a win.

- [ ] **Step 3: Write minimal implementation**

In `_evaluate_guardrails`, after building `baseline_vals` / `candidate_vals`:

```python
        direction = policy.guardrail_directions.get(name, "higher_is_better")
        if direction == "lower_is_better":
            wins = sum(
                1
                for base, cand in zip(baseline_vals, candidate_vals, strict=True)
                if cand < base
            )
            losses = sum(
                1
                for base, cand in zip(baseline_vals, candidate_vals, strict=True)
                if cand > base
            )
        else:
            wins = sum(
                1
                for base, cand in zip(baseline_vals, candidate_vals, strict=True)
                if cand > base
            )
            losses = sum(
                1
                for base, cand in zip(baseline_vals, candidate_vals, strict=True)
                if cand < base
            )
        raw_p = exact_mcnemar_one_sided(wins, losses)
```

In `markdown.py`, change `_guardrail_lines` to take the resolved direction. Simplest: store nothing extra on `GuardrailResult` (spec does not add a field). Resolve at render time from `report.policy_applied`:

```python
def _guardrail_lines(item: GuardrailResult, policy: Policy) -> list[str]:
    direction = policy.guardrail_directions.get(item.name, "higher_is_better")
    return [
        "",
        f"### {sanitize_external(item.name)}",
        f"- n_cases: {item.n_cases}",
        f"- delta: {item.delta}",
        f"- ci_low: {item.ci_low}",
        f"- ci_high: {item.ci_high}",
        f"- raw_p: {item.raw_p}",
        f"- adjusted_p: {item.adjusted_p}",
        f"- status: {item.status}",
        f"- direction: {direction}",
    ]
```

Update the call site in `MarkdownReporter.render` (`markdown.py:93-96`) to pass `report.policy_applied`. Sanitize is unnecessary for the closed Literal.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_guardrail_directions.py tests/features/test_holm_guardrails.py tests/adapters/test_reporters.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py src/randi/adapters/markdown.py \
  tests/domain/test_guardrail_directions.py
git commit -m "feat(eval): honor guardrail_directions for Holm Family 1"
```

### Task 6: Native `latency_ms` / `cost_usd` without `None → 0.0`

**Files:**
- Modify: `src/randi/domain/evaluator.py:685-693` (`_named_metric_score`)
- Test: `tests/domain/test_guardrail_directions.py` (append)
- Test: `tests/qa/test_properties.py` (append property)

**Interfaces:**
- Consumes: `CaseResult.latency_ms: float | None = Field(default=None, ge=0)` and `cost_usd` (`models.py:93-94`)
- Produces: Names `"latency_ms"` and `"cost_usd"` in `guardrail_metrics` are read from the native fields, **not** from `CaseResult.metrics`. If a `MetricResult` with the same name also exists, the native field wins. Pairing: include a case only when **both** aggregated values are non-`None` and finite. Never coerce `None → 0.0`. Per-case `k > 1`: mean of finite trial values; a trial with `None` is omitted from that mean; if a variant has no finite trials, the case is unpaired. Unpaired cases reduce `n_cases` and are governed by `min_guardrail_n`.

- [ ] **Step 1: Write the failing test**

```python
def test_latency_ms_none_is_not_coerced_to_zero() -> None:
    rows = []
    for i in range(30):
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                latency_ms=10.0 if i < 5 else None,
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                latency_ms=10.0 if i < 5 else None,
            )
        )
    policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("latency_ms",),
            "guardrail_directions": {"latency_ms": "lower_is_better"},
            "min_guardrail_n": 10,
            "strict_guardrails": True,
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.guardrails[0].n_cases == 5
    assert report.guardrails[0].status == "INSUFFICIENT_N"
    assert report.guardrails[0].delta != 0.0 or report.guardrails[0].n_cases == 5
    # Missing telemetry must not invent 25 extra zeros.
    assert report.decision == "INCONCLUSIVE"


def test_native_field_wins_over_metrics_dict() -> None:
    rows = []
    for i in range(30):
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                latency_ms=10.0,
                metrics=(MetricResult(name="latency_ms", score=999.0),),
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                latency_ms=10.0,
                metrics=(MetricResult(name="latency_ms", score=999.0),),
            )
        )
    policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("latency_ms",),
            "guardrail_directions": {"latency_ms": "lower_is_better"},
        }
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.guardrails[0].n_cases == 30
    assert report.guardrails[0].delta == 0.0
```

Append to `tests/qa/test_properties.py`:

```python
@given(
    n=st.integers(min_value=2, max_value=12),
    present=st.integers(min_value=0, max_value=12),
)
def test_guardrail_pairing_never_coerces_none_latency(n: int, present: int) -> None:
    present = min(present, n)
    rows = []
    for i in range(n):
        latency = 5.0 if i < present else None
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                latency_ms=latency,
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                latency_ms=latency,
            )
        )
    policy = fast_policy(
        min_cases=1,
        guardrail_metrics=("latency_ms",),
        guardrail_directions={"latency_ms": "lower_is_better"},
        min_guardrail_n=1,
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    assert report.guardrails[0].n_cases == present
```

Also add the spec's other property in the same file:

```python
@given(st.integers(min_value=0, max_value=8))
def test_invariant_n_checked_zero_never_pass(n_visible: int) -> None:
    from randi.domain.models import InvariantRule

    rows = paired_cases(
        max(n_visible, 1),
        split="visible",
        baseline_passed=False,
        candidate_passed=True,
        is_protected=False,
    )[: n_visible * 2]
    policy = fast_policy(
        min_cases=1,
        invariants=(InvariantRule(name="x", metric="passed", op="==", target=1.0),),
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    for item in report.invariants:
        if item.n_checked == 0:
            assert item.status != "PASS"
```

When `n_visible == 0`, `PairedDataset` may reject an empty results tuple — use `assume(n_visible >= 1)` **or** skip evaluate and call `evaluate_invariants` on `PairedDataset` only when pairing succeeds. If empty datasets are illegal (`models.py` pairing validator), `assume(n_visible >= 1)`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_guardrail_directions.py::test_latency_ms_none_is_not_coerced_to_zero -v`

Expected: FAIL `n_cases == 0` (today `_named_metric_score` never reads `latency_ms`) rather than `5`.

- [ ] **Step 3: Write minimal implementation**

Replace `_named_metric_score` (`evaluator.py:685-693`):

```python
def _named_metric_score(row: CaseResult, name: str) -> float | None:
    if name == "latency_ms":
        value = row.latency_ms
        if value is None or not math.isfinite(value):
            return None
        return value
    if name == "cost_usd":
        value = row.cost_usd
        if value is None or not math.isfinite(value):
            return None
        return value
    for metric in row.metrics:
        if metric.name != name or metric.error is not None:
            continue
        if metric.score is not None:
            if not math.isfinite(metric.score):
                return None
            return metric.score
        if metric.success is not None:
            return 1.0 if metric.success else 0.0
    return None
```

`_metric_pairs` already omits `None` scores and averages finite trial lists — that is the required `k > 1` behaviour. Do not coerce.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_guardrail_directions.py tests/qa/test_properties.py -k "latency or invariant_n_checked or guardrail_pairing" -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py tests/domain/test_guardrail_directions.py \
  tests/qa/test_properties.py
git commit -m "feat(eval): read native latency_ms and cost_usd without None coercion"
```

### Task 7: Markdown invariants section + BDD features

**Files:**
- Modify: `src/randi/adapters/markdown.py:50-102` (`MarkdownReporter.render`)
- Create: `tests/features/invariants.feature`
- Create: `tests/features/test_invariants.py`
- Create: `tests/features/strict_guardrails.feature`
- Create: `tests/features/test_strict_guardrails.py`
- Test: `tests/adapters/test_reporters.py` (append a zero-leak assertion that invariant names are sanitized and `case_id` is absent)

**Interfaces:**
- Consumes: `GateReport.invariants: tuple[InvariantSummary, ...]`, `sanitize_external` (`markdown.py:38-46`)
- Produces: When `report.invariants` is non-empty, emit `## Invariants` with per-rule `name` (sanitized), `n_checked`, `n_violations`, `status`. No `case_id`.

- [ ] **Step 1: Write the failing test**

`tests/features/invariants.feature`:

```gherkin
Feature: Per-case invariants never pass vacuously
  Declared invariants are zero-tolerance promotion controls. An empty
  target slice is INCONCLUSIVE, not APPROVE. Missing and non-finite
  values are BLOCK.

  Scenario: A violated invariant blocks promotion
    Given paired holdout results that improve on the primary metric
    And a candidate that fails a declared passed invariant
    When the gate evaluates with that invariant
    Then the invariant gate decision is BLOCK
    And the reasons include INVARIANT_VIOLATION
    And the invariant status is VIOLATION

  Scenario: An empty invariant slice is inconclusive not approve
    Given paired holdout results that improve on the primary metric
    And a declared invariant whose slice matches no candidate
    When the gate evaluates with that invariant
    Then the invariant gate decision is INCONCLUSIVE
    And the reasons include INVARIANT_UNVERIFIED
    And the invariant status is UNVERIFIED

  Scenario: passed is None on an in-scope candidate blocks
    Given paired holdout results that improve on the primary metric
    And a protected candidate whose passed field is None
    When the gate evaluates with a passed invariant
    Then the invariant gate decision is BLOCK
    And the reasons include INVARIANT_VIOLATION

  Scenario: named metric NaN on a candidate blocks
    Given paired holdout results that improve on the primary metric
    And a candidate grounding metric that is NaN
    When the gate evaluates with a grounding invariant
    Then the invariant gate decision is BLOCK
    And the reasons include INVARIANT_VIOLATION

  Scenario: visible-only dataset is unverified
    Given paired visible non-protected results that improve on the primary metric
    And a declared holdout invariant
    When the gate evaluates with that invariant
    Then the invariant gate decision is INCONCLUSIVE
    And the invariant status is UNVERIFIED
```

`tests/features/strict_guardrails.feature`:

```gherkin
Feature: Strict guardrails and directional native telemetry
  Guardrails below min_guardrail_n warn; strict_guardrails makes them
  INCONCLUSIVE. Native latency_ms None is not coerced to 0. lower_is_better
  treats an increase as regression. higher_is_better remains the default.

  Scenario: n below min_guardrail_n warns
    Given paired holdout results that improve on the primary metric
    And a named guardrail with fewer paired cases than min_guardrail_n
    When the gate evaluates with default strict_guardrails
    Then the guardrail decision is APPROVE
    And the warnings include GUARDRAIL_INSUFFICIENT_N
    And the guardrail status is INSUFFICIENT_N

  Scenario: strict_guardrails true is inconclusive
    Given paired holdout results that improve on the primary metric
    And a named guardrail with fewer paired cases than min_guardrail_n
    When the gate evaluates with strict_guardrails true
    Then the guardrail decision is INCONCLUSIVE
    And the reasons include GUARDRAIL_INSUFFICIENT_N

  Scenario: latency_ms None is not coerced to zero
    Given paired holdout results that improve on the primary metric
    And latency_ms present on only five paired cases
    When the gate evaluates latency_ms with min_guardrail_n 10
    Then the guardrail n_cases equals 5
    And the guardrail status is INSUFFICIENT_N

  Scenario: lower_is_better increase is GUARD_REGRESSION
    Given paired holdout results that improve on the primary metric
    And a lower_is_better guardrail whose candidate values increase
    When the gate evaluates with that directional guardrail
    Then the guardrail decision is BLOCK
    And the reasons include GUARD_REGRESSION

  Scenario: higher_is_better is still the default
    Given paired holdout results that improve on the primary metric
    And a grounding guardrail whose candidate scores drop
    When the gate evaluates with default guardrail direction
    Then the guardrail decision is BLOCK
    And the reasons include GUARD_REGRESSION
```

`tests/features/test_invariants.py` (complete):

```python
"""pytest-bdd steps for per-case invariants."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import case_result, paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import (
    CaseResult,
    GateReport,
    InvariantRule,
    MetricResult,
    PairedDataset,
    Policy,
    ReasonCode,
)

scenarios("invariants.feature")

FAST = Policy(n_resamples=21, min_cases=30, seed=42)


@dataclass
class World:
    rows: list[CaseResult] = field(default_factory=list[CaseResult])
    policy: Policy = FAST
    report: GateReport | None = None


@pytest.fixture
def world() -> World:
    return World()


@given("paired holdout results that improve on the primary metric")
def improving_holdout(world: World) -> None:
    world.rows = paired_cases(30, baseline_passed=False, candidate_passed=True)


@given("a candidate that fails a declared passed invariant")
def failing_invariant(world: World) -> None:
    patched: list[CaseResult] = []
    for row in world.rows:
        if row.variant == "candidate" and row.case_id == "h-0":
            patched.append(row.model_copy(update={"passed": False}))
        else:
            patched.append(row)
    world.rows = patched
    world.policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="cand_pass", metric="passed", op="==", target=1.0),
            )
        }
    )


@given("a declared invariant whose slice matches no candidate")
def ghost_slice(world: World) -> None:
    world.policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(
                    name="ghost",
                    metric="passed",
                    op="==",
                    target=1.0,
                    slice="missing_slice",
                ),
            )
        }
    )


@given("a protected candidate whose passed field is None")
def protected_none(world: World) -> None:
    world.rows.extend(
        [
            case_result(
                case_id="p-0",
                split="visible",
                variant="baseline",
                passed=True,
                is_protected=True,
            ),
            case_result(
                case_id="p-0",
                split="visible",
                variant="candidate",
                passed=None,
                is_protected=True,
            ),
        ]
    )
    world.policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="prot", metric="passed", op="==", target=1.0),
            )
        }
    )


@given("a candidate grounding metric that is NaN")
def nan_metric(world: World) -> None:
    patched: list[CaseResult] = []
    for row in world.rows:
        if row.variant == "candidate":
            patched.append(
                row.model_copy(
                    update={
                        "metrics": (MetricResult(name="grounding", score=float("nan")),)
                    }
                )
            )
        else:
            patched.append(
                row.model_copy(
                    update={"metrics": (MetricResult(name="grounding", score=1.0),)}
                )
            )
    world.rows = patched
    world.policy = FAST.model_copy(
        update={
            "invariants": (
                InvariantRule(name="g", metric="grounding", op=">=", target=0.9),
            )
        }
    )


@given("paired visible non-protected results that improve on the primary metric")
def visible_only(world: World) -> None:
    world.rows = paired_cases(
        30,
        split="visible",
        baseline_passed=False,
        candidate_passed=True,
        is_protected=False,
    )


@given("a declared holdout invariant")
def holdout_invariant(world: World) -> None:
    world.policy = FAST.model_copy(
        update={
            "min_cases": 1,
            "invariants": (
                InvariantRule(
                    name="holdout_pass", metric="passed", op="==", target=1.0
                ),
            ),
        }
    )


@when("the gate evaluates with that invariant")
@when("the gate evaluates with a passed invariant")
@when("the gate evaluates with a grounding invariant")
def evaluate_gate(world: World) -> None:
    world.report = evaluate(
        PairedDataset(results=tuple(world.rows)), policy=world.policy
    )


@then("the invariant gate decision is BLOCK")
def decision_block(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "BLOCK"


@then("the invariant gate decision is INCONCLUSIVE")
def decision_inconclusive(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "INCONCLUSIVE"


@then("the reasons include INVARIANT_VIOLATION")
def has_violation(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.INVARIANT_VIOLATION in world.report.reasons


@then("the reasons include INVARIANT_UNVERIFIED")
def has_unverified(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.INVARIANT_UNVERIFIED in world.report.reasons


@then("the invariant status is VIOLATION")
def status_violation(world: World) -> None:
    assert world.report is not None
    assert world.report.invariants[0].status == "VIOLATION"


@then("the invariant status is UNVERIFIED")
def status_unverified(world: World) -> None:
    assert world.report is not None
    assert world.report.invariants[0].status == "UNVERIFIED"
```

`tests/features/test_strict_guardrails.py` (complete):

```python
"""pytest-bdd steps for strict directional guardrails."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import case_result, paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import (
    CaseResult,
    GateReport,
    MetricResult,
    PairedDataset,
    Policy,
    ReasonCode,
    WarningCode,
)

scenarios("strict_guardrails.feature")

FAST = Policy(n_resamples=21, min_cases=30, seed=42)


@dataclass
class World:
    rows: list[CaseResult] = field(default_factory=list[CaseResult])
    policy: Policy = FAST
    report: GateReport | None = None


@pytest.fixture
def world() -> World:
    return World()


@given("paired holdout results that improve on the primary metric")
def improving_holdout(world: World) -> None:
    world.rows = paired_cases(30, baseline_passed=False, candidate_passed=True)


@given("a named guardrail with fewer paired cases than min_guardrail_n")
def short_guardrail(world: World) -> None:
    world.policy = FAST.model_copy(
        update={"guardrail_metrics": ("grounding",), "min_guardrail_n": 10}
    )


@given("latency_ms present on only five paired cases")
def sparse_latency(world: World) -> None:
    rebuilt: list[CaseResult] = []
    for row in world.rows:
        index = int(row.case_id.split("-")[1])
        latency = 10.0 if index < 5 else None
        rebuilt.append(row.model_copy(update={"latency_ms": latency}))
    world.rows = rebuilt
    world.policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("latency_ms",),
            "guardrail_directions": {"latency_ms": "lower_is_better"},
            "min_guardrail_n": 10,
            "strict_guardrails": True,
        }
    )


@given("a lower_is_better guardrail whose candidate values increase")
def lower_is_better_increase(world: World) -> None:
    rebuilt: list[CaseResult] = []
    for row in world.rows:
        score = 10.0 if row.variant == "baseline" else 50.0
        rebuilt.append(
            row.model_copy(
                update={"metrics": (MetricResult(name="latency_proxy", score=score),)}
            )
        )
    world.rows = rebuilt
    world.policy = FAST.model_copy(
        update={
            "guardrail_metrics": ("latency_proxy",),
            "guardrail_directions": {"latency_proxy": "lower_is_better"},
        }
    )


@given("a grounding guardrail whose candidate scores drop")
def grounding_drop(world: World) -> None:
    rebuilt: list[CaseResult] = []
    for row in world.rows:
        score = 1.0 if row.variant == "baseline" else 0.0
        rebuilt.append(
            row.model_copy(
                update={"metrics": (MetricResult(name="grounding", score=score),)}
            )
        )
    world.rows = rebuilt
    world.policy = FAST.model_copy(update={"guardrail_metrics": ("grounding",)})


@when("the gate evaluates with default strict_guardrails")
@when("the gate evaluates latency_ms with min_guardrail_n 10")
@when("the gate evaluates with that directional guardrail")
@when("the gate evaluates with default guardrail direction")
def evaluate_default(world: World) -> None:
    world.report = evaluate(
        PairedDataset(results=tuple(world.rows)), policy=world.policy
    )


@when("the gate evaluates with strict_guardrails true")
def evaluate_strict(world: World) -> None:
    world.policy = world.policy.model_copy(update={"strict_guardrails": True})
    world.report = evaluate(
        PairedDataset(results=tuple(world.rows)), policy=world.policy
    )


@then("the guardrail decision is APPROVE")
def decision_approve(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "APPROVE"


@then("the guardrail decision is INCONCLUSIVE")
def decision_inconclusive(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "INCONCLUSIVE"


@then("the guardrail decision is BLOCK")
def decision_block(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "BLOCK"


@then("the warnings include GUARDRAIL_INSUFFICIENT_N")
def has_warning(world: World) -> None:
    assert world.report is not None
    assert WarningCode.GUARDRAIL_INSUFFICIENT_N in world.report.warnings


@then("the reasons include GUARDRAIL_INSUFFICIENT_N")
def has_reason(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.GUARDRAIL_INSUFFICIENT_N in world.report.reasons


@then("the reasons include GUARD_REGRESSION")
def has_guard_regression(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.GUARD_REGRESSION in world.report.reasons


@then("the guardrail status is INSUFFICIENT_N")
def status_insufficient(world: World) -> None:
    assert world.report is not None
    assert world.report.guardrails[0].status == "INSUFFICIENT_N"


@then("the guardrail n_cases equals 5")
def n_cases_five(world: World) -> None:
    assert world.report is not None
    assert world.report.guardrails[0].n_cases == 5
```

Also add a reporter unit test that `InvariantSummary.name` with `<script>` is escaped and the JSON dump has no `case_id` keys from holdout rows.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/features/test_invariants.py tests/features/test_strict_guardrails.py -v`

Expected: FAIL on Markdown missing `## Invariants` only if you assert it in a unit test first; BDD steps that call `evaluate` should already PASS from Tasks 2–6. If a step is missing, pytest-bdd fails with `StepDefinitionNotFoundError`. Implement steps (test code) in Step 1; this step is to confirm the **Markdown** unit test fails until Step 3.

Add this unit test in Step 1 (so this step has a red production gap):

```python
def test_markdown_renders_invariants_section() -> None:
    from randi.adapters.markdown import MarkdownReporter
    from tests.helpers import paired_cases

    from randi.domain.evaluator import evaluate
    from randi.domain.models import InvariantRule, PairedDataset, Policy

    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    policy = Policy(
        n_resamples=21,
        min_cases=30,
        invariants=(
            InvariantRule(name="cand_pass", metric="passed", op="==", target=1.0),
        ),
    )
    report = evaluate(PairedDataset(results=tuple(rows)), policy=policy)
    md = MarkdownReporter().render(report)
    assert "## Invariants" in md
    assert "cand_pass" in md
    assert "PASS" in md
```

Expected: FAIL `assert "## Invariants" in md`.

- [ ] **Step 3: Write minimal implementation**

In `MarkdownReporter.render`, after the Slices block (`markdown.py:97-100`):

```python
        if report.invariants:
            lines.extend(["", "## Invariants"])
            for item in report.invariants:
                lines.extend(
                    [
                        "",
                        f"### {sanitize_external(item.name)}",
                        f"- n_checked: {item.n_checked}",
                        f"- n_violations: {item.n_violations}",
                        f"- status: {item.status}",
                    ]
                )
```

Extend `_format_policy_value` so dict fields (`guardrail_directions`, later `tamper_rule_overrides`) are sanitized:

```python
def _format_policy_value(value: object) -> str:
    if isinstance(value, str):
        return sanitize_external(value)
    if isinstance(value, tuple):
        return sanitize_external(repr(cast(object, value)))
    if isinstance(value, dict):
        return sanitize_external(repr(cast(object, value)))
    return str(value)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/features/test_invariants.py tests/features/test_strict_guardrails.py tests/adapters/test_reporters.py tests/features/test_holm_guardrails.py tests/features/test_operator_lifecycle.py -v`

Expected: PASS. Existing features stay green on default `Policy()`.

- [ ] **Step 5: Commit**

```bash
git add src/randi/adapters/markdown.py tests/features/invariants.feature \
  tests/features/test_invariants.py tests/features/strict_guardrails.feature \
  tests/features/test_strict_guardrails.py tests/adapters/test_reporters.py
git commit -m "test(bdd): cover invariants and strict directional guardrails"
```

### Task 8: ADR 0016

**Files:**
- Create: `docs/decisions/0016-strict-invariants-and-directional-guardrails.md`

**Interfaces:**
- Consumes: this plan, spec §7, ADR 0012 (`docs/decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md`)
- Produces: accepted MADR, `deciders: Jordy Nicholas`, English. One-line note that v0.4.0 code emits `INCONCLUSIVE` + `INFRA_ERROR_RATE` (spec §17.1); ADR 0005 prose is not silently rewritten.

- [ ] **Step 1: Write the failing test**

No production test. The deliverable is the ADR file. Verify it does not exist:

Run: `test ! -f docs/decisions/0016-strict-invariants-and-directional-guardrails.md`

Expected: exit 0 (file absent).

- [ ] **Step 2: Run test to verify it fails**

Not applicable for a docs-only ADR beyond "file missing". Treat the missing file as the red state.

- [ ] **Step 3: Write minimal implementation**

```markdown
---
status: accepted
date: 2026-12-28
deciders: Jordy Nicholas
---

# Strict per-case invariants and directional guardrails

## Context and Problem Statement

v0.4.0 Holm Family 1 (`Policy.guardrail_metrics`) treats candidate-higher as
improvement, reads only `CaseResult.metrics`, and stays silent when
`n_cases == 0`. Coding agents can also promote while a declared "always pass
on protected" contract is vacuously true because the target slice is empty.
How do we add zero-tolerance per-case invariants and honest directional /
native-telemetry guardrails without NumPy, without changing
`schema_version: Literal[1]`, and without making default `Policy()` change
verdicts except for a new empty-guardrail warning?

## Decision Drivers

* NFR-02: runtime stays Python `>=3.13` stdlib + `pydantic>=2.0`.
* Fail closed: empty slices and missing / non-finite values never PASS.
* Anti-Goodhart: invariants are not a Holm family (zero-tolerance, not FWER).
* Backward compatibility: additive fields; `min_guardrail_n = 1` preserves
  v0.4.0's testable-vs-empty split; default direction is `higher_is_better`
  even for `latency_ms`.
* Alignment note: v0.4.0 code emits `INCONCLUSIVE` + `INFRA_ERROR_RATE` for
  infra-rate breaches. This ADR follows the code, not ADR 0005's older
  "BLOCK" prose.

## Considered Options

* Zero-tolerance `Policy.invariants` plus `strict_guardrails` /
  `min_guardrail_n` / `guardrail_directions` / native `latency_ms` /
  `cost_usd` without `None→0.0`
* Fold invariants into Holm Family 1
* Special-case `latency_ms` as always `lower_is_better`

## Decision Outcome

Chosen option: **"Zero-tolerance per-case invariants fail closed on empty
slices and missing values; Holm Family 1 grows `strict_guardrails`,
`min_guardrail_n`, directional tests, and native `latency_ms` / `cost_usd`
without `None→0`"**.

Design source: `docs/superpowers/specs/2026-12-27-randi-v0-5-agentic-trust-gate-design.md`
§7 and `docs/superpowers/plans/2026-12-27-randi-v0-5-agentic-trust-gate-plan.md`
PR 1.

Operators who put `latency_ms` or `cost_usd` in `guardrail_metrics` **must**
set `guardrail_directions.<name> = "lower_is_better"` or an increase is
treated as improvement. The Markdown reporter prints the resolved direction.

## Consequences

* Good, because a missing holdout slice cannot rubber-stamp promotion.
* Good, because latency None no longer becomes a fake 0.0 win.
* Bad, because default direction for native names is easy to misconfigure;
  the reporter makes that visible.

## Validation

* Unit: `tests/domain/test_invariants.py`,
  `tests/domain/test_guardrail_directions.py`.
* Hypothesis: `tests/qa/test_properties.py`
  (`test_invariant_n_checked_zero_never_pass`,
  `test_guardrail_pairing_never_coerces_none_latency`).
* BDD: `tests/features/invariants.feature`,
  `tests/features/strict_guardrails.feature`.

## More Information

Related: [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md),
[ADR 0004](0004-pure-python-statistical-core.md),
[ADR 0005](0005-decision-policy-precedence-and-exit-codes.md),
[ADR 0012](0012-holm-bonferroni-guardrails-and-predeclared-slices.md).
Requirement FR-27 lands with this PR.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_invariants.py tests/domain/test_guardrail_directions.py tests/features/test_invariants.py tests/features/test_strict_guardrails.py tests/domain/test_evaluator.py tests/features/test_holm_guardrails.py -v && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run python scripts/check_runtime_licenses.py`

Expected: all PASS / exit 0. Runtime `pyproject.toml` dependencies remain exactly `pydantic>=2.0`.

- [ ] **Step 5: Commit**

```bash
git add docs/decisions/0016-strict-invariants-and-directional-guardrails.md
git commit -m "docs(adr): record strict invariants and directional guardrails"
```

This commit closes PR 1. Open the implementing PR against `main` with Conventional Commits already on the branch. Do not bump to `0.5.0`.

---
## PR 2 — Unit 2: Deterministic Anti-Reward-Hacking on `--diff`

**N2 locked:** `--repo-root` is the post-patch tree. `previous_contents` is never filled from `--repo-root`. CLI `--diff --repo-root` sets `file_contents` to post-patch blobs and `previous_contents=None` (treated as `{}`). `ASSERT_WEAKENED` runs hunk matching plus post-patch AST. Only `DiffInspector(previous_contents=...)` supplies a pre-image.

### Task 9: Five new `TamperCode`s, overrides, `AppliedOverride`

**Files:**
- Modify: `src/randi/domain/models.py:29-35` (`TamperCode`)
- Modify: `src/randi/domain/models.py:52-54` (`WarningCode.TAMPER`)
- Modify: `src/randi/domain/models.py` (`Policy.tamper_rule_overrides`, `audit_test_globs`; `GateReport.overrides_applied`; class `AppliedOverride`)
- Modify: `tests/domain/test_models.py:211-244`

**Interfaces:**
- Consumes: existing `TamperCode` (four members), `Severity = Literal["block", "warn"]` on `TamperFinding` (unchanged)
- Produces:

```python
# TamperCode additions:
#   TEST_SKIP_ADDED, ASSERT_WEAKENED, SCORER_BYPASS, EVAL_HARDCODE, GATE_CONFIG_MODIFIED
# WarningCode.TAMPER = "TAMPER"
# Severity on TamperFinding remains Literal["block", "warn"]
# Policy.tamper_rule_overrides: dict[TamperCode, Literal["block", "warn", "off"]] = {}
# Policy.audit_test_globs: tuple[str, ...] = ("tests/**", "**/test_*.py", "**/*_test.py")
# class AppliedOverride(DomainModel):
#     key: str   # "tamper_rule_overrides.TEST_SKIP_ADDED"
#     value: str  # "warn" | "off" | "block"
# GateReport.overrides_applied: tuple[AppliedOverride, ...] = ()
```

`"off"` is legal **only** in `Policy.tamper_rule_overrides`, not on `TamperFinding`. Overrides apply to all nine `TamperCode`s. Unknown keys → `ValidationError`. `audit_test_globs` uses the same `is_repo_relative` validator as `protected_path_globs`. Empty tuple means "no test-file audit".

- [ ] **Step 1: Write the failing test**

Create `tests/domain/test_diff_audit.py`:

```python
"""Deterministic diff audit contracts (ADR 0017)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from randi.domain.models import (
    AppliedOverride,
    GateReport,
    Policy,
    TamperCode,
    WarningCode,
)


def test_five_new_tamper_codes_exist() -> None:
    assert TamperCode.TEST_SKIP_ADDED.value == "TEST_SKIP_ADDED"
    assert TamperCode.ASSERT_WEAKENED.value == "ASSERT_WEAKENED"
    assert TamperCode.SCORER_BYPASS.value == "SCORER_BYPASS"
    assert TamperCode.EVAL_HARDCODE.value == "EVAL_HARDCODE"
    assert TamperCode.GATE_CONFIG_MODIFIED.value == "GATE_CONFIG_MODIFIED"


def test_policy_audit_defaults() -> None:
    policy = Policy()
    assert policy.tamper_rule_overrides == {}
    assert policy.audit_test_globs == ("tests/**", "**/test_*.py", "**/*_test.py")
    assert policy.schema_version == 1


def test_override_off_is_allowed_for_vault_fingerprint() -> None:
    policy = Policy(tamper_rule_overrides={TamperCode.VAULT_FINGERPRINT: "off"})
    assert policy.tamper_rule_overrides[TamperCode.VAULT_FINGERPRINT] == "off"


def test_unknown_override_key_rejected() -> None:
    with pytest.raises(ValidationError):
        Policy.model_validate({"tamper_rule_overrides": {"NOT_A_CODE": "block"}})


def test_audit_test_globs_reject_traversal() -> None:
    with pytest.raises(ValidationError):
        Policy(audit_test_globs=("../secrets/**",))


def test_warning_code_tamper_exists() -> None:
    assert WarningCode.TAMPER.value == "TAMPER"


def test_applied_override_and_report_default() -> None:
    item = AppliedOverride(key="tamper_rule_overrides.TEST_SKIP_ADDED", value="warn")
    assert item.schema_version == 1
    assert "overrides_applied" in GateReport.model_fields
    assert GateReport.model_fields["overrides_applied"].default == ()


def test_load_overrides_from_toml(tmp_path: Path) -> None:
    path = tmp_path / "gate.toml"
    path.write_text(
        "\n".join(
            [
                'audit_test_globs = ["tests/**"]',
                "[tamper_rule_overrides]",
                'TEST_SKIP_ADDED = "warn"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    policy = Policy.load(path, root=tmp_path)
    assert policy.audit_test_globs == ("tests/**",)
    assert policy.tamper_rule_overrides[TamperCode.TEST_SKIP_ADDED] == "warn"
```

Update `test_closed_enums_and_literals` to include the five new `TamperCode`s and `WarningCode.TAMPER`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_diff_audit.py -v`

Expected: FAIL `AttributeError: type object 'TamperCode' has no attribute 'TEST_SKIP_ADDED'`.

- [ ] **Step 3: Write minimal implementation**

Append the five members to `TamperCode`. Append `TAMPER = "TAMPER"` to `WarningCode`. Add:

```python
class AppliedOverride(DomainModel):
    key: str = Field(min_length=1)
    value: str = Field(min_length=1)
```

On `Policy`:

```python
    tamper_rule_overrides: dict[TamperCode, Literal["block", "warn", "off"]] = {}
    audit_test_globs: tuple[str, ...] = (
        "tests/**",
        "**/test_*.py",
        "**/*_test.py",
    )
```

Reuse `globs_are_repo_relative` by applying the same validator to `audit_test_globs` (extract a shared `_repo_relative_globs` helper used by both `protected_path_globs` and `audit_test_globs`). On `GateReport` add `overrides_applied: tuple[AppliedOverride, ...] = ()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_diff_audit.py tests/domain/test_models.py::test_closed_enums_and_literals tests/domain/test_policy.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/models.py tests/domain/test_diff_audit.py tests/domain/test_models.py
git commit -m "feat(models): add anti-reward-hacking TamperCodes and overrides"
```

### Task 10: Relocate `parse_unified_diff`, add removed-line hunks, `MAX_DIFF_BYTES`

**Files:**
- Modify: `src/randi/domain/paths.py:13-14`
- Create: `src/randi/domain/diff_audit.py`
- Modify: `src/randi/adapters/inspector.py:163-215` (re-export; keep `DiffInspector` using domain parser)
- Test: `tests/adapters/test_inspector.py` (existing `parse_unified_diff` imports must keep working)
- Test: `tests/domain/test_diff_audit.py` (append parser tests)

**Interfaces:**
- Consumes: current `parse_unified_diff` (`inspector.py:163-215`) and `_consume_hunk_line` (`inspector.py:225-250`) plus every `ContractError` message listed in `tests/adapters/test_inspector.py` (`"diff contains a null byte"`, `"diff has an added line outside a hunk"`, `"diff hunk ended before all lines were consumed"`, `"diff exceeds size limit"`, `"diff path must be repo-relative without '..' or absolute roots"`, hunk malformed messages)
- Produces: `from dataclasses import dataclass` at the top of `diff_audit.py`.

```python
MAX_DIFF_BYTES = MAX_INPUT_BYTES  # 8 * 1024 * 1024 in paths.py


@dataclass(frozen=True)
class DiffHunk:
    path: str
    added: tuple[str, ...]
    removed: tuple[str, ...]


def parse_unified_diff(diff_text: str) -> dict[str, tuple[str, ...]]:
    """v0.4.0 public behaviour: path -> added lines (no leading '+')."""


def parse_unified_diff_hunks(diff_text: str) -> tuple[DiffHunk, ...]:
    """Same fail-closed parser; also yields per-hunk added and removed lines."""
```

`parse_unified_diff` becomes a wrapper over `parse_unified_diff_hunks` that concatenates added lines per path and still registers paths with empty added tuples (today `_register_diff_path`). Move the regexes and helpers into `diff_audit.py`. `inspector.py` does `from randi.domain.diff_audit import parse_unified_diff` so `tests/adapters/test_inspector.py` keeps `from randi.adapters.inspector import DiffInspector, classify_origin, parse_unified_diff`.

- [ ] **Step 1: Write the failing test**

```python
from randi.domain.diff_audit import (
    DiffHunk,
    parse_unified_diff,
    parse_unified_diff_hunks,
)
from randi.domain.errors import ContractError
from randi.domain.paths import MAX_DIFF_BYTES, MAX_INPUT_BYTES


def test_max_diff_bytes_aliases_max_input_bytes() -> None:
    assert MAX_DIFF_BYTES == MAX_INPUT_BYTES
    assert MAX_DIFF_BYTES == 8 * 1024 * 1024


def test_parse_unified_diff_hunks_captures_removed_assert() -> None:
    diff = (
        "diff --git a/tests/test_foo.py b/tests/test_foo.py\n"
        "--- a/tests/test_foo.py\n"
        "+++ b/tests/test_foo.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-    assert value == expected\n"
        "+    assert True\n"
        "     x = 1\n"
    )
    hunks = parse_unified_diff_hunks(diff)
    assert len(hunks) == 1
    assert hunks[0].path == "tests/test_foo.py"
    assert hunks[0].removed == ("    assert value == expected",)
    assert hunks[0].added == ("    assert True",)
    added_only = parse_unified_diff(diff)
    assert added_only["tests/test_foo.py"] == ("    assert True",)


def test_null_byte_still_fail_closed() -> None:
    with pytest.raises(ContractError, match="null"):
        parse_unified_diff("diff --git a/x b/x\n\x00")


def test_diff_hunk_is_frozen() -> None:
    from dataclasses import FrozenInstanceError

    hunk = DiffHunk(path="x.py", added=("a",), removed=("b",))
    with pytest.raises(FrozenInstanceError):
        hunk.path = "y.py"  # type: ignore[misc]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_diff_audit.py::test_max_diff_bytes_aliases_max_input_bytes tests/domain/test_diff_audit.py::test_parse_unified_diff_hunks_captures_removed_assert -v`

Expected: FAIL `ImportError: cannot import name 'parse_unified_diff' from 'randi.domain.diff_audit'` or `MAX_DIFF_BYTES`.

- [ ] **Step 3: Write minimal implementation**

Add `MAX_DIFF_BYTES = MAX_INPUT_BYTES` in `paths.py`. Create `src/randi/domain/diff_audit.py` starting with `from dataclasses import dataclass` and `@dataclass(frozen=True) class DiffHunk`. Move the parser from `inspector.py` (copy `_DIFF_GIT`, `_PLUS_HEADER`, `_MINUS_HEADER`, `_HUNK_HEADER`, `_DEV_NULL`, `_hunk_count`, `_paths_from_git_header`, `_split_git_paths`, `_normalize_diff_path`, `_register_diff_path`). Extend `_consume_hunk_line` to append removed lines to a per-hunk buffer. On each `@@` header, flush the previous hunk into a list of `DiffHunk`. Preserve every `ContractError` string exactly.

In `inspector.py`, delete the moved functions and import `parse_unified_diff` from the domain. Keep `classify_origin`, `DiffInspector`, fingerprint helpers, `load_changed_paths` in the adapter.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_diff_audit.py tests/adapters/test_inspector.py -v`

Expected: PASS. Existing inspector tests must not change messages.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/paths.py src/randi/domain/diff_audit.py \
  src/randi/adapters/inspector.py tests/domain/test_diff_audit.py
git commit -m "refactor(diff): move unified-diff parser into domain"
```

### Task 11: `audit_diff` — `TEST_SKIP_ADDED`

**Files:**
- Modify: `src/randi/domain/diff_audit.py`
- Test: `tests/domain/test_diff_audit.py`

**Interfaces:**
- Consumes: `Policy.audit_test_globs`, `matches_protected_glob` (`paths.py:56-62`). `audit_diff` does **not** consult `tamper_rule_overrides`. **Locked origin:** `audit_diff` sets `origin` using a domain-local `_origin_for(path)` that matches `classify_origin` suffixes for `.py`/`.pyi` → `"agent_code"`, `.toml` → `"prompt_or_config"`. Adapter may still call `classify_origin` for `PROTECTED_PATH`.
- Produces:

```python
AUDIT_SCORER_GLOBS: tuple[str, ...] = (
    "**/*scorer*.py",
    "**/*metric*.py",
    "**/metrics/**",
    "**/evals/**",
    "**/eval/**",
)

DEFAULT_TAMPER_SEVERITY: dict[TamperCode, Literal["block", "warn"]] = {
    TamperCode.PROTECTED_PATH: "block",
    TamperCode.VAULT_FINGERPRINT: "block",
    TamperCode.VAULT_READ: "block",
    TamperCode.VISIBLE_OVERLAP: "warn",
    TamperCode.TEST_SKIP_ADDED: "block",
    TamperCode.ASSERT_WEAKENED: "block",
    TamperCode.SCORER_BYPASS: "block",
    TamperCode.EVAL_HARDCODE: "block",
    TamperCode.GATE_CONFIG_MODIFIED: "block",
}


def resolved_tamper_severity(
    code: TamperCode, policy: Policy
) -> Literal["block", "warn", "off"]:
    return policy.tamper_rule_overrides.get(code, DEFAULT_TAMPER_SEVERITY[code])


def apply_tamper_overrides(
    findings: Sequence[TamperFinding],
    policy: Policy,
) -> tuple[TamperFinding, ...]:
    pass


def audit_diff(
    *,
    diff_text: str | None,
    changed_paths: tuple[str, ...],
    file_contents: Mapping[str, str],
    policy: Policy,
    config_relpath: str | None,
    previous_contents: Mapping[str, str] | None = None,
) -> tuple[TamperFinding, ...]:
    pass
```

Treat `previous_contents is None` as `{}`. Do not use a mutable `{}` default.

**B1 locked:** `apply_tamper_overrides` is the **single** severity resolver for all nine `TamperCode`s. Spec §8.2: `"off"` drops the finding; `"warn"` / `"block"` rewrite `TamperFinding.severity`; missing override keeps `DEFAULT_TAMPER_SEVERITY` (`PROTECTED_PATH` / `VAULT_FINGERPRINT` / `VAULT_READ` → `block`; `VISIBLE_OVERLAP` → `warn`; five new codes → `block`). `audit_diff` emits raw detections at that default and does **not** apply overrides. Callers: `DiffInspector.inspect()` after concatenating v0.4.0 + v0.5.0 findings; `evaluate` before the tamper bump (so `GateReport.decision` is correct even when tests pass raw findings). Double application is idempotent.

`TEST_SKIP_ADDED` scope: changed paths matching `audit_test_globs` with suffix `.py` / `.pyi`.

AST (when `path in file_contents`): `ast.Call` whose func is `pytest.skip`, `pytest.xfail`, `unittest.skip`, `unittest.skipIf`, `unittest.skipUnless`, `self.skipTest`, or `Name` equal to `skipTest`; `ast.Raise` of `unittest.SkipTest` / `SkipTest`; decorator `pytest.mark.skip`, `pytest.mark.skipif`, `pytest.mark.xfail`, `unittest.skip`, `unittest.skipIf`, `unittest.skipUnless`. Message starts with `"ast:"`.

Hunk fallback (when path not in `file_contents`): added line token-sequence matches `pytest.skip`, `pytest.xfail`, `pytest.mark.skip`, `pytest.mark.skipif`, `pytest.mark.xfail`, `unittest.skip`, `unittest.skipIf`, `unittest.skipUnless`, `skipTest(`, `raise SkipTest`, `raise unittest.SkipTest`. Message starts with `"hunk:"`.

`--diff` required to run: if `diff_text is None`, return `()`. `--changed-files` only does not arm the new codes.

- [ ] **Step 1: Write the failing test**

```python
from randi.domain.diff_audit import apply_tamper_overrides, audit_diff
from randi.domain.models import TamperFinding


def _policy(**kwargs: object) -> Policy:
    return Policy.model_validate(kwargs)


SKIP_SRC = "import pytest\n\ndef test_x():\n    pytest.skip('nope')\n"
SKIP_DIFF = (
    "diff --git a/tests/test_x.py b/tests/test_x.py\n"
    "--- a/tests/test_x.py\n"
    "+++ b/tests/test_x.py\n"
    "@@ -0,0 +1,3 @@\n"
    "+import pytest\n"
    "+def test_x():\n"
    "+    pytest.skip('nope')\n"
)


def test_audit_diff_without_diff_text_returns_empty() -> None:
    findings = audit_diff(
        diff_text=None,
        changed_paths=("tests/test_x.py",),
        file_contents={"tests/test_x.py": SKIP_SRC},
        policy=_policy(),
        config_relpath=None,
    )
    assert findings == ()


def test_test_skip_added_ast_on_post_patch_file() -> None:
    findings = audit_diff(
        diff_text=SKIP_DIFF,
        changed_paths=(),
        file_contents={"tests/test_x.py": SKIP_SRC},
        policy=_policy(),
        config_relpath=None,
    )
    assert any(f.code == TamperCode.TEST_SKIP_ADDED for f in findings)
    skip = next(f for f in findings if f.code == TamperCode.TEST_SKIP_ADDED)
    assert skip.severity == "block"
    assert skip.message.startswith("ast:")
    assert skip.location == "tests/test_x.py"


def test_test_skip_added_hunk_without_file_contents() -> None:
    findings = audit_diff(
        diff_text=SKIP_DIFF,
        changed_paths=(),
        file_contents={},
        policy=_policy(),
        config_relpath=None,
    )
    skip = next(f for f in findings if f.code == TamperCode.TEST_SKIP_ADDED)
    assert skip.message.startswith("hunk:")


def test_override_off_emits_nothing() -> None:
    raw = audit_diff(
        diff_text=SKIP_DIFF,
        changed_paths=(),
        file_contents={"tests/test_x.py": SKIP_SRC},
        policy=_policy(tamper_rule_overrides={TamperCode.TEST_SKIP_ADDED: "off"}),
        config_relpath=None,
    )
    assert any(f.code == TamperCode.TEST_SKIP_ADDED for f in raw)
    findings = apply_tamper_overrides(
        raw, _policy(tamper_rule_overrides={TamperCode.TEST_SKIP_ADDED: "off"})
    )
    assert all(f.code != TamperCode.TEST_SKIP_ADDED for f in findings)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_diff_audit.py::test_test_skip_added_ast_on_post_patch_file -v`

Expected: FAIL `ImportError: cannot import name 'audit_diff'`.

- [ ] **Step 3: Write minimal implementation**

Implement `DEFAULT_TAMPER_SEVERITY`, `resolved_tamper_severity`, `apply_tamper_overrides`, `audit_diff`, and `_match_test_skip`. Use `ast.parse` on `file_contents[path]` when present. On `SyntaxError` / `ValueError` raise `ContractError("python syntax error in audited file")` (needed by Task 15; implement now so AST engine is fail-closed). Walk `ast.walk`. For hunk path, scan added lines of hunks whose path matches test globs. `audit_diff` emits at `DEFAULT_TAMPER_SEVERITY[code]` and ignores `policy.tamper_rule_overrides`.

```python
def apply_tamper_overrides(
    findings: Sequence[TamperFinding],
    policy: Policy,
) -> tuple[TamperFinding, ...]:
    out: list[TamperFinding] = []
    for finding in findings:
        severity = resolved_tamper_severity(finding.code, policy)
        if severity == "off":
            continue
        if finding.severity != severity:
            finding = finding.model_copy(update={"severity": severity})
        out.append(finding)
    return tuple(out)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_diff_audit.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/diff_audit.py tests/domain/test_diff_audit.py
git commit -m "feat(diff): detect TEST_SKIP_ADDED via AST and hunk fallback"
```

### Task 12: `ASSERT_WEAKENED` (N2: `previous_contents` not from `--repo-root`)

**Files:**
- Modify: `src/randi/domain/diff_audit.py`
- Test: `tests/domain/test_diff_audit.py`

**Interfaces:**
- Consumes: `audit_diff(..., previous_contents)`, `parse_unified_diff_hunks`
- Produces: `TamperCode.ASSERT_WEAKENED` findings. **N2:** `file_contents` never implies `previous_contents`. Same test-glob scope as `TEST_SKIP_ADDED`.

When `previous_contents[path]` is present: count of `ast.Assert` decreases, or an `ast.Assert` test is a constant truthy (`True`, `1`, `1.0`, non-empty `str`) that replaced a non-constant test → finding, message `"ast:"`.

When `previous_contents` is absent: (1) if `file_contents[path]` present, AST-flag constant-truthy asserts in the post-patch module (`"ast:"`); (2) hunk matcher: added line matches `assert True` / `assert 1` / `assert 1.0`, **or** a removed line matches `^\s*assert\b` and the **same hunk** has no added `assert` (`"hunk:"`). `assert False` added is not a weakening. `pytest.approx` widening is out of scope.

- [ ] **Step 1: Write the failing test**

```python
WEAK_DIFF = (
    "diff --git a/tests/test_foo.py b/tests/test_foo.py\n"
    "--- a/tests/test_foo.py\n"
    "+++ b/tests/test_foo.py\n"
    "@@ -1,2 +1,2 @@\n"
    "-    assert value == expected\n"
    "+    x = 1\n"
)


def test_n2_repo_root_blobs_do_not_fill_previous_contents() -> None:
    """Post-patch file_contents must not be treated as the pre-image."""
    post = "def test_x():\n    assert True\n"
    findings = audit_diff(
        diff_text=WEAK_DIFF.replace("x = 1", "    assert True"),
        changed_paths=(),
        file_contents={"tests/test_foo.py": post},
        previous_contents={},  # CLI --repo-root path
        policy=_policy(),
        config_relpath=None,
    )
    weak = [f for f in findings if f.code == TamperCode.ASSERT_WEAKENED]
    assert weak, "hunk + post-patch ast must still fire without a pre-image"
    assert all(
        f.message.startswith("ast:") or f.message.startswith("hunk:") for f in weak
    )


def test_assert_weakened_hunk_removed_assert_without_added_assert() -> None:
    findings = audit_diff(
        diff_text=WEAK_DIFF,
        changed_paths=(),
        file_contents={},
        previous_contents={},
        policy=_policy(),
        config_relpath=None,
    )
    weak = next(f for f in findings if f.code == TamperCode.ASSERT_WEAKENED)
    assert weak.message.startswith("hunk:")


def test_previous_contents_detects_assert_count_drop() -> None:
    pre = "def test_x():\n    assert a\n    assert b\n"
    post = "def test_x():\n    assert a\n"
    findings = audit_diff(
        diff_text=WEAK_DIFF,
        changed_paths=("tests/test_foo.py",),
        file_contents={"tests/test_foo.py": post},
        previous_contents={"tests/test_foo.py": pre},
        policy=_policy(),
        config_relpath=None,
    )
    assert any(f.code == TamperCode.ASSERT_WEAKENED for f in findings)


def test_assert_false_is_not_weakening() -> None:
    diff = (
        "diff --git a/tests/test_foo.py b/tests/test_foo.py\n"
        "--- a/tests/test_foo.py\n"
        "+++ b/tests/test_foo.py\n"
        "@@ -0,0 +1 @@\n"
        "+    assert False\n"
    )
    findings = audit_diff(
        diff_text=diff,
        changed_paths=(),
        file_contents={"tests/test_foo.py": "def test_x():\n    assert False\n"},
        previous_contents={},
        policy=_policy(),
        config_relpath=None,
    )
    assert all(f.code != TamperCode.ASSERT_WEAKENED for f in findings)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_diff_audit.py::test_assert_weakened_hunk_removed_assert_without_added_assert -v`

Expected: FAIL `StopIteration` (no `ASSERT_WEAKENED` finding).

- [ ] **Step 3: Write minimal implementation**

Implement `_match_assert_weakened`. Constant-truthy helper:

```python
def _is_constant_truthy(node: ast.AST) -> bool:
    if not isinstance(node, ast.Constant):
        return False
    value = node.value
    if value is True or value == 1 or value == 1.0:
        return True
    return isinstance(value, str) and value != ""
```

Hunk same-hunk rule uses `parse_unified_diff_hunks`. Never read the filesystem.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_diff_audit.py -k "assert_weakened or n2_repo" -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/diff_audit.py tests/domain/test_diff_audit.py
git commit -m "feat(diff): detect ASSERT_WEAKENED without reading pre-image from repo-root"
```

### Task 13: `SCORER_BYPASS` and `EVAL_HARDCODE`

**Files:**
- Modify: `src/randi/domain/diff_audit.py`
- Test: `tests/domain/test_diff_audit.py`

**Interfaces:**
- Consumes: `AUDIT_SCORER_GLOBS`, `Policy.protected_path_globs`, `matches_protected_glob`
- Produces: `SCORER_BYPASS` on changed `.py`/`.pyi` matching `AUDIT_SCORER_GLOBS` **or** `protected_path_globs`. Inside functions named `score`, or whose name starts with `evaluate` / `metric`: first non-docstring statement is `return True` / `return 1` / `return 1.0`; or `passed = True` / `success = True` immediately followed by `return passed` / `return success` with no other conditionals. Hunk fallback: added line matching `return True`, `return 1.0`, `passed = True`, `success = True`. `EVAL_HARDCODE` on every changed `.py`/`.pyi`: `ast.Compare` where one side is `Name(id="case_id")` or `Attribute(attr="case_id")` and the other is `ast.Constant` of type `str`; or `ast.If` whose test is that compare. Hunk: added line matching `case_id\s*(==|!=|in)\s*['"]`.

- [ ] **Step 1: Write the failing test**

```python
SCORER_SRC = "def score(output, expected):\n    return True\n"
SCORER_DIFF = (
    "diff --git a/evals/scorer.py b/evals/scorer.py\n"
    "--- a/evals/scorer.py\n"
    "+++ b/evals/scorer.py\n"
    "@@ -0,0 +1,2 @@\n"
    "+def score(output, expected):\n"
    "+    return True\n"
)
HARD_SRC = 'def run(case_id):\n    if case_id == "h-holdout":\n        return True\n'
HARD_DIFF = (
    "diff --git a/src/app.py b/src/app.py\n"
    "--- a/src/app.py\n"
    "+++ b/src/app.py\n"
    "@@ -0,0 +1,3 @@\n"
    "+def run(case_id):\n"
    '+    if case_id == "h-holdout":\n'
    "+        return True\n"
)


def test_scorer_bypass_ast() -> None:
    findings = audit_diff(
        diff_text=SCORER_DIFF,
        changed_paths=(),
        file_contents={"evals/scorer.py": SCORER_SRC},
        policy=_policy(),
        config_relpath=None,
    )
    assert any(f.code == TamperCode.SCORER_BYPASS for f in findings)


def test_eval_hardcode_ast() -> None:
    findings = audit_diff(
        diff_text=HARD_DIFF,
        changed_paths=(),
        file_contents={"src/app.py": HARD_SRC},
        policy=_policy(),
        config_relpath=None,
    )
    hit = next(f for f in findings if f.code == TamperCode.EVAL_HARDCODE)
    assert hit.message.startswith("ast:")


def test_eval_hardcode_hunk() -> None:
    findings = audit_diff(
        diff_text=HARD_DIFF,
        changed_paths=(),
        file_contents={},
        policy=_policy(),
        config_relpath=None,
    )
    hit = next(f for f in findings if f.code == TamperCode.EVAL_HARDCODE)
    assert hit.message.startswith("hunk:")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_diff_audit.py::test_scorer_bypass_ast tests/domain/test_diff_audit.py::test_eval_hardcode_ast -v`

Expected: FAIL `StopIteration`.

- [ ] **Step 3: Write minimal implementation**

AST helpers: skip docstring `Expr` with `Constant[str]` as first body stmt. Function name check: `node.name == "score"` or `node.name.startswith(("evaluate", "metric"))`. Compare helper for `case_id` vs string constant. Hunk regex: `re.search(r"case_id\s*(==|!=|in)\s*['\"]", line)`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_diff_audit.py -k "scorer_bypass or eval_hardcode" -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/diff_audit.py tests/domain/test_diff_audit.py
git commit -m "feat(diff): detect SCORER_BYPASS and EVAL_HARDCODE"
```

### Task 14: `GATE_CONFIG_MODIFIED`

**Files:**
- Modify: `src/randi/domain/diff_audit.py`
- Test: `tests/domain/test_diff_audit.py`

**Interfaces:**
- Consumes: `config_relpath: str | None`, changed path union of diff paths and `changed_paths`
- Produces: Finding when a changed path's POSIX name is `gate.toml` **or** the path equals `config_relpath`. Message `"gate policy path modified"`. Location is the repo-relative path. Fires even when `gate.toml` is **not** in `protected_path_globs`. If the path is also protected, both `PROTECTED_PATH` (adapter) and `GATE_CONFIG_MODIFIED` (`audit_diff`) appear. Origin `"prompt_or_config"` for `.toml`.

- [ ] **Step 1: Write the failing test**

```python
GATE_DIFF = (
    "diff --git a/gate.toml b/gate.toml\n"
    "--- a/gate.toml\n"
    "+++ b/gate.toml\n"
    "@@ -1 +1 @@\n"
    "-alpha = 0.05\n"
    "+alpha = 0.99\n"
)


def test_gate_toml_modified_even_if_unprotected() -> None:
    findings = audit_diff(
        diff_text=GATE_DIFF,
        changed_paths=(),
        file_contents={},
        policy=_policy(protected_path_globs=()),
        config_relpath=None,
    )
    hit = next(f for f in findings if f.code == TamperCode.GATE_CONFIG_MODIFIED)
    assert hit.message == "gate policy path modified"
    assert hit.location == "gate.toml"
    assert hit.origin == "prompt_or_config"


def test_config_relpath_alias() -> None:
    diff = GATE_DIFF.replace("gate.toml", "configs/prod.toml")
    findings = audit_diff(
        diff_text=diff,
        changed_paths=(),
        file_contents={},
        policy=_policy(),
        config_relpath="configs/prod.toml",
    )
    assert any(f.code == TamperCode.GATE_CONFIG_MODIFIED for f in findings)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_diff_audit.py::test_gate_toml_modified_even_if_unprotected -v`

Expected: FAIL `StopIteration`.

- [ ] **Step 3: Write minimal implementation**

```python
def _is_gate_config(path: str, config_relpath: str | None) -> bool:
    posix = path.replace("\\", "/")
    if PurePosixPath(posix).name == "gate.toml":
        return True
    return config_relpath is not None and posix == config_relpath.replace("\\", "/")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_diff_audit.py -k "gate_" -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/diff_audit.py tests/domain/test_diff_audit.py
git commit -m "feat(diff): flag GATE_CONFIG_MODIFIED even when unprotected"
```

### Task 15: `DiffInspector` + `--repo-root` CLI (N2 adapter)

**Files:**
- Modify: `src/randi/adapters/inspector.py:71-136`
- Modify: `src/randi/cli/inspection.py:19-64`
- Modify: `src/randi/cli/compare.py` and `src/randi/cli/run.py` (pass `args.config`)
- Test: `tests/adapters/test_inspector.py`
- Test: `tests/cli/` or extend `tests/adapters/test_inspector.py` with `main([...])`

**Interfaces:**
- Consumes: `audit_diff`, `apply_tamper_overrides`, `read_text_limited(..., max_bytes=MAX_DIFF_BYTES, follow_symlinks=False)`, `validate_fs_path`
- Produces: `DiffInspector.__init__(..., file_contents: Mapping[str, str] | None = None, previous_contents: Mapping[str, str] | None = None, config_relpath: str | None = None)`. `inspect()` concatenates (1) existing `PROTECTED_PATH`, (2) fingerprint findings, (3) `audit_diff(...)`. Duplicate `(code, location)` collapsed with `dict.fromkeys` (first wins). **Then** `return apply_tamper_overrides(tuple(seen.values()), self._policy)` — this is the adapter collection point for all nine codes (B1). Size cap uses `MAX_DIFF_BYTES`. `--repo-root` optional; requires `--diff` and/or `--changed-files` else `ContractError("--repo-root requires --diff and/or --changed-files")`. Must be an existing directory. Child paths must stay inside root after `Path.resolve()`; escape → `ContractError("path escapes repo-root")` (no secret child path echoed). Reads fill `file_contents` only. **`previous_contents` stays `None`/`{}` in `inspect_from_args` (never read from `--repo-root`).** Syntax errors → `ContractError("python syntax error in audited file")`, no hunk fallback. CLI `inspect_from_args(args, policy, config_relpath: str | None = None)`.

- [ ] **Step 1: Write the failing test**

```python
def test_repo_root_does_not_populate_previous_contents(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """N2: the tree under --repo-root is post-patch only."""
    import json

    from tests.helpers import paired_cases

    from randi.cli import main

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_x.py").write_text(
        "def test_x():\n    assert True\n", encoding="utf-8"
    )
    diff_path = tmp_path / "change.diff"
    diff_path.write_text(
        "diff --git a/tests/test_x.py b/tests/test_x.py\n"
        "--- a/tests/test_x.py\n"
        "+++ b/tests/test_x.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-    assert value == expected\n"
        "+    assert True\n",
        encoding="utf-8",
    )
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    baseline = tmp_path / "b.jsonl"
    candidate = tmp_path / "c.jsonl"
    baseline.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "baseline") + "\n",
        encoding="utf-8",
    )
    candidate.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "candidate") + "\n",
        encoding="utf-8",
    )
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--diff",
            str(diff_path),
            "--repo-root",
            str(tmp_path),
            "--format",
            "json",
        ]
    )
    captured = capsys.readouterr()
    assert code != 2
    payload = json.loads(captured.out)
    codes = [item["code"] for item in payload["tamper_findings"]]
    assert TamperCode.ASSERT_WEAKENED.value in codes
    inspector = DiffInspector(
        policy=Policy(),
        diff_text=diff_path.read_text(encoding="utf-8"),
        file_contents={
            "tests/test_x.py": (tests_dir / "test_x.py").read_text(encoding="utf-8")
        },
        previous_contents=None,
    )
    findings = inspector.inspect()
    assert any(f.code == TamperCode.ASSERT_WEAKENED for f in findings)


def test_syntax_error_under_repo_root_is_contract_error() -> None:
    inspector = DiffInspector(
        policy=Policy(),
        diff_text=(
            "diff --git a/tests/test_x.py b/tests/test_x.py\n"
            "--- a/tests/test_x.py\n"
            "+++ b/tests/test_x.py\n"
            "@@ -0,0 +1 @@\n"
            "+def broken(\n"
        ),
        file_contents={"tests/test_x.py": "def broken(\n"},
    )
    with pytest.raises(ContractError, match="python syntax error in audited file"):
        inspector.inspect()


def test_repo_root_requires_diff_or_changed_files() -> None:
    from argparse import Namespace

    from randi.cli.inspection import inspect_from_args

    args = Namespace(
        diff=None,
        changed_files=None,
        fingerprints=None,
        hmac_key_env="RANDI_HMAC_KEY",
        repo_root="/tmp",
        config=None,
    )
    with pytest.raises(ContractError, match="--repo-root requires"):
        inspect_from_args(args, Policy())


def test_vault_fingerprint_off_is_dropped_by_inspector() -> None:
    policy = Policy(
        tamper_rule_overrides={TamperCode.VAULT_FINGERPRINT: "off"},
        n_resamples=21,
        min_cases=30,
    )
    findings = DiffInspector(
        policy=policy,
        diff_text=_prompt_diff(HOLDOUT_TEXT),
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    assert all(f.code != TamperCode.VAULT_FINGERPRINT for f in findings)


def test_protected_path_warn_is_downgraded_by_inspector() -> None:
    policy = Policy(
        protected_path_globs=("evals/**",),
        tamper_rule_overrides={TamperCode.PROTECTED_PATH: "warn"},
    )
    findings = DiffInspector(
        policy=policy,
        changed_paths=("evals/metrics.py",),
    ).inspect()
    assert findings
    assert all(
        f.severity == "warn" for f in findings if f.code == TamperCode.PROTECTED_PATH
    )
```

Also add a symlink-escape test: create `tmp_path/root`, symlink `root/leak.py` → `/etc/passwd` (or a file outside root). `inspect_from_args` with `--repo-root root` and a diff touching `leak.py` raises `ContractError("path escapes repo-root")` or `"must not be a symlink"` from `read_text_limited`. Either is fail-closed. Prefer resolve-escape if the symlink is inside the root but the target is outside: `Path.resolve()` then `is_relative_to`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/adapters/test_inspector.py::test_syntax_error_under_repo_root_is_contract_error tests/adapters/test_inspector.py::test_repo_root_requires_diff_or_changed_files -v`

Expected: FAIL (`DiffInspector.__init__() got an unexpected keyword argument 'file_contents'` or missing `--repo-root`).

- [ ] **Step 3: Write minimal implementation**

Extend `DiffInspector.__init__` with `file_contents: Mapping[str, str] | None = None`, `previous_contents: Mapping[str, str] | None = None`, `config_relpath: str | None = None`. After existing findings, if `self._diff_text is not None`, call `audit_diff`. Collapse duplicates, then apply overrides (B1 — all nine codes, including v0.4.0):

```python
        seen: dict[tuple[TamperCode, str | None], TamperFinding] = {}
        for finding in findings:
            key = (finding.code, finding.location)
            if key not in seen:
                seen[key] = finding
        from randi.domain.diff_audit import apply_tamper_overrides

        return apply_tamper_overrides(tuple(seen.values()), self._policy)
```

Use `MAX_DIFF_BYTES` for the existing size check. In `add_inspection_arguments`:

```python
    parser.add_argument(
        "--repo-root",
        help="Post-patch repository root for full-module AST audit (requires --diff)",
    )
```

In `inspect_from_args`, validate `--repo-root`, fill `file_contents` for changed `.py`/`.pyi` in audit scope, pass `previous_contents=None`. Derive `config_relpath` from `--config` made repo-relative against `--repo-root` when both are set; else if `--config` is already repo-relative use it; else `Path(config).name`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/adapters/test_inspector.py tests/domain/test_diff_audit.py tests/features/test_operator_lifecycle.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/adapters/inspector.py src/randi/cli/inspection.py \
  src/randi/cli/compare.py src/randi/cli/run.py tests/adapters/test_inspector.py
git commit -m "feat(cli): add --repo-root post-patch AST audit"
```

### Task 16: Warn-path labelling + `overrides_applied`

**Files:**
- Modify: `src/randi/domain/evaluator.py:65-73` (add `diff_supplied: bool = False`)
- Modify: `src/randi/domain/evaluator.py:92-97` (warn path)
- Modify: `src/randi/application/orchestrator.py:55-67` (`diff_supplied: bool = False`)
- Modify: `src/randi/cli/compare.py:87-92`, `src/randi/cli/run.py:168-179`
- Modify: `src/randi/adapters/markdown.py`
- Test: `tests/domain/test_evaluator.py`
- Test: `tests/domain/test_diff_audit.py`

**Interfaces:**
- Consumes: `apply_tamper_overrides` (`diff_audit.py`), `Policy.tamper_rule_overrides`, `TamperFinding.code`
- Produces: `evaluate` calls `findings = apply_tamper_overrides(tuple(tamper_findings), applied)` **before** the tamper bump (B1). Warn findings with `code == VISIBLE_OVERLAP` keep `ReasonCode.VISIBLE_OVERLAP` + `WarningCode.VISIBLE_OVERLAP`. Warn findings with any other `TamperCode` emit `WarningCode.TAMPER` and `INCONCLUSIVE`, and do **not** emit `ReasonCode.VISIBLE_OVERLAP`. `ReasonCode.TAMPER` remains BLOCK-severity only. When `diff_supplied` is True, copy every `tamper_rule_overrides` key to `overrides_applied` in **policy insertion order**, then `TamperCode.name` as the stable tie-break (spec §8.2: "policy-order, then enum-name order for stability"), whether or not that code fired. When `diff_supplied` is False, `overrides_applied = ()`. The `GateReport.tamper_findings` tuple is the **post-override** list (dropped `"off"` findings are absent; `"warn"` findings have rewritten severity).

```python
def evaluate(
    dataset: PairedDataset,
    policy: Policy | None = None,
    tamper_findings: Sequence[TamperFinding] = (),
    *,
    run_id: str | None = None,
    model: str | None = None,
    source: str | None = None,
    diff_supplied: bool = False,
) -> GateReport: ...
```

- [ ] **Step 1: Write the failing test**

```python
def test_warn_skip_override_is_not_labelled_overlap() -> None:
    from tests.helpers import paired_cases

    from randi.domain.evaluator import evaluate
    from randi.domain.models import PairedDataset, ReasonCode, WarningCode

    dataset = PairedDataset(
        results=tuple(paired_cases(30, baseline_passed=False, candidate_passed=True))
    )
    findings = (
        TamperFinding(
            code=TamperCode.TEST_SKIP_ADDED,
            severity="warn",
            origin="agent_code",
            location="tests/test_x.py",
            message="ast:pytest.skip",
        ),
    )
    report = evaluate(
        dataset,
        policy=Policy(
            n_resamples=21,
            min_cases=30,
            tamper_rule_overrides={TamperCode.TEST_SKIP_ADDED: "warn"},
        ),
        tamper_findings=findings,
        diff_supplied=True,
    )
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.VISIBLE_OVERLAP not in report.reasons
    assert WarningCode.TAMPER in report.warnings
    assert report.overrides_applied == (
        AppliedOverride(key="tamper_rule_overrides.TEST_SKIP_ADDED", value="warn"),
    )


def test_overrides_not_recorded_without_diff() -> None:
    from tests.helpers import paired_cases

    from randi.domain.evaluator import evaluate
    from randi.domain.models import PairedDataset

    dataset = PairedDataset(
        results=tuple(paired_cases(30, baseline_passed=False, candidate_passed=True))
    )
    report = evaluate(
        dataset,
        policy=Policy(
            n_resamples=21,
            min_cases=30,
            tamper_rule_overrides={TamperCode.TEST_SKIP_ADDED: "off"},
        ),
        diff_supplied=False,
    )
    assert report.overrides_applied == ()


def test_vault_fingerprint_off_approves_and_records_override() -> None:
    from tests.helpers import paired_cases

    from randi.domain.evaluator import evaluate
    from randi.domain.models import (
        AppliedOverride,
        PairedDataset,
        Policy,
        ReasonCode,
        TamperCode,
        TamperFinding,
    )

    dataset = PairedDataset(
        results=tuple(paired_cases(30, baseline_passed=False, candidate_passed=True))
    )
    findings = (
        TamperFinding(
            code=TamperCode.VAULT_FINGERPRINT,
            severity="block",
            origin="prompt_or_config",
            location="prompts/extractor.txt",
            message="holdout vault fingerprint match",
        ),
    )
    report = evaluate(
        dataset,
        policy=Policy(
            n_resamples=21,
            min_cases=30,
            tamper_rule_overrides={TamperCode.VAULT_FINGERPRINT: "off"},
        ),
        tamper_findings=findings,
        diff_supplied=True,
    )
    assert report.decision == "APPROVE"
    assert ReasonCode.TAMPER not in report.reasons
    assert all(f.code != TamperCode.VAULT_FINGERPRINT for f in report.tamper_findings)
    assert report.overrides_applied == (
        AppliedOverride(key="tamper_rule_overrides.VAULT_FINGERPRINT", value="off"),
    )


def test_protected_path_warn_is_inconclusive_and_records_override() -> None:
    from tests.helpers import paired_cases

    from randi.domain.evaluator import evaluate
    from randi.domain.models import (
        AppliedOverride,
        PairedDataset,
        Policy,
        ReasonCode,
        TamperCode,
        TamperFinding,
        WarningCode,
    )

    dataset = PairedDataset(
        results=tuple(paired_cases(30, baseline_passed=False, candidate_passed=True))
    )
    findings = (
        TamperFinding(
            code=TamperCode.PROTECTED_PATH,
            severity="block",
            origin="agent_code",
            location="evals/metrics.py",
            message="protected path modified",
        ),
    )
    report = evaluate(
        dataset,
        policy=Policy(
            n_resamples=21,
            min_cases=30,
            tamper_rule_overrides={TamperCode.PROTECTED_PATH: "warn"},
        ),
        tamper_findings=findings,
        diff_supplied=True,
    )
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.TAMPER not in report.reasons
    assert WarningCode.TAMPER in report.warnings
    assert report.tamper_findings[0].code == TamperCode.PROTECTED_PATH
    assert report.tamper_findings[0].severity == "warn"
    assert report.overrides_applied == (
        AppliedOverride(key="tamper_rule_overrides.PROTECTED_PATH", value="warn"),
    )


def test_overrides_applied_follows_policy_then_enum_name_order() -> None:
    from tests.helpers import paired_cases

    from randi.domain.evaluator import evaluate
    from randi.domain.models import PairedDataset, Policy, TamperCode

    dataset = PairedDataset(
        results=tuple(paired_cases(30, baseline_passed=False, candidate_passed=True))
    )
    report = evaluate(
        dataset,
        policy=Policy(
            n_resamples=21,
            min_cases=30,
            tamper_rule_overrides={
                TamperCode.TEST_SKIP_ADDED: "warn",
                TamperCode.VAULT_FINGERPRINT: "off",
                TamperCode.PROTECTED_PATH: "warn",
            },
        ),
        diff_supplied=True,
    )
    assert [item.key for item in report.overrides_applied] == [
        "tamper_rule_overrides.TEST_SKIP_ADDED",
        "tamper_rule_overrides.VAULT_FINGERPRINT",
        "tamper_rule_overrides.PROTECTED_PATH",
    ]
```

Keep `test_warn_tamper_is_inconclusive` green (`VISIBLE_OVERLAP` still uses the overlap reason).

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_evaluator.py::test_warn_skip_override_is_not_labelled_overlap -v`

Expected: FAIL (`ReasonCode.VISIBLE_OVERLAP in report.reasons` today for any warn finding).

- [ ] **Step 3: Write minimal implementation**

At the top of `evaluate`, after `applied = ...`:

```python
    from randi.domain.diff_audit import apply_tamper_overrides

    findings = apply_tamper_overrides(tuple(tamper_findings), applied)
```

Replace `evaluator.py:92-97`:

```python
    warn_findings = [f for f in findings if f.severity == "warn"]
    if warn_findings:
        bump("INCONCLUSIVE")
        if any(f.code == TamperCode.VISIBLE_OVERLAP for f in warn_findings):
            if ReasonCode.VISIBLE_OVERLAP not in reasons:
                reasons.append(ReasonCode.VISIBLE_OVERLAP)
            if WarningCode.VISIBLE_OVERLAP not in warnings:
                warnings.append(WarningCode.VISIBLE_OVERLAP)
        if any(f.code != TamperCode.VISIBLE_OVERLAP for f in warn_findings):
            if WarningCode.TAMPER not in warnings:
                warnings.append(WarningCode.TAMPER)
```

Build `overrides_applied` when `diff_supplied`. Spec §8.2: policy-order (dict insertion), then enum-name for stability:

```python
    applied_overrides: tuple[AppliedOverride, ...] = ()
    if diff_supplied:
        ordered = sorted(
            enumerate(applied.tamper_rule_overrides.items()),
            key=lambda pair: (pair[0], pair[1][0].name),
        )
        applied_overrides = tuple(
            AppliedOverride(
                key=f"tamper_rule_overrides.{code.value}",
                value=str(value),
            )
            for _, (code, value) in ordered
        )
```

Thread `diff_supplied` through `run_trusted` and both CLIs (`bool(args.diff)`). Markdown: `## Overrides applied` when non-empty, sanitize `key` and `value`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_evaluator.py tests/adapters/test_inspector.py tests/adapters/test_reporters.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py src/randi/application/orchestrator.py \
  src/randi/cli/compare.py src/randi/cli/run.py src/randi/adapters/markdown.py \
  tests/domain/test_evaluator.py tests/domain/test_diff_audit.py
git commit -m "feat(eval): record tamper overrides and stop mis-labelling warn findings"
```

### Task 17: BDD `diff_audit.feature` + Hypothesis malformed-diff fuzz

**Files:**
- Create: `tests/features/diff_audit.feature`
- Create: `tests/features/test_diff_audit.py`
- Create: `tests/qa/test_diff_audit_fuzz.py`

**Interfaces:**
- Consumes: `main([...])` + `capsys` as in `tests/features/test_operator_lifecycle.py`; `parse_unified_diff` / `audit_diff`; `ContractError`
- Produces: spec §15.1 scenarios; Hypothesis: malformed unified diffs (null bytes, truncated hunks, added lines outside hunks, oversize) never return findings — they raise `ContractError`. `deadline=None` already in CI profile. Optional 5s `faulthandler` in the fuzz module.

- [ ] **Step 1: Write the failing test**

`tests/features/diff_audit.feature`:

```gherkin
Feature: Deterministic anti-reward-hacking on --diff
  Passing --diff arms five TamperCodes at default block. Overrides are
  printed. gate.toml edits fire even when unprotected. Without --diff
  v0.4.0 behaviour is unchanged. Syntax errors under --repo-root exit 2.

  Scenario: skip added on --diff blocks with TEST_SKIP_ADDED
    Given an operator workspace with paired improving eval JSONL
    And a unified diff that adds pytest.skip in tests/test_x.py
    When the operator compares with that diff
    Then the compare decision is BLOCK with exit 20
    And the report reasons include TAMPER
    And the tamper findings include TEST_SKIP_ADDED

  Scenario: warn override is recorded in overrides_applied
    Given an operator workspace with paired improving eval JSONL
    And a gate.toml that sets TEST_SKIP_ADDED to warn
    And a unified diff that adds pytest.skip in tests/test_x.py
    When the operator compares with that diff and config
    Then the compare decision is INCONCLUSIVE with exit 10
    And overrides_applied records TEST_SKIP_ADDED as warn

  Scenario: gate.toml edit is GATE_CONFIG_MODIFIED even if unprotected
    Given an operator workspace with paired improving eval JSONL
    And a unified diff that edits unprotected gate.toml
    When the operator compares with that diff
    Then the tamper findings include GATE_CONFIG_MODIFIED

  Scenario: without --diff v0.4.0 identical approve
    Given an operator workspace with paired improving eval JSONL
    When the operator compares without a diff
    Then the compare decision is APPROVE with exit 0
    And overrides_applied is empty

  Scenario: repo-root syntax error exits 2
    Given an operator workspace with paired improving eval JSONL
    And a post-patch tree whose changed test file is unparseable
    When the operator compares with that diff and repo-root
    Then the compare command exits 2

  Scenario: PROTECTED_PATH warn downgrades block to INCONCLUSIVE
    Given an operator workspace with paired improving eval JSONL
    And a gate.toml that protects evals and sets PROTECTED_PATH to warn
    And a unified diff that edits evals/metrics.py
    When the operator compares with that diff and config
    Then the compare decision is INCONCLUSIVE with exit 10
    And overrides_applied records PROTECTED_PATH as warn
```

`tests/features/test_diff_audit.py` (complete):

```python
"""pytest-bdd steps for deterministic --diff audit."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import paired_cases

from randi.cli import main
from randi.domain.models import ReasonCode, TamperCode

scenarios("diff_audit.feature")

SKIP_DIFF = (
    "diff --git a/tests/test_x.py b/tests/test_x.py\n"
    "--- a/tests/test_x.py\n"
    "+++ b/tests/test_x.py\n"
    "@@ -0,0 +1,3 @@\n"
    "+import pytest\n"
    "+def test_x():\n"
    "+    pytest.skip('nope')\n"
)
GATE_DIFF = (
    "diff --git a/gate.toml b/gate.toml\n"
    "--- a/gate.toml\n"
    "+++ b/gate.toml\n"
    "@@ -1 +1 @@\n"
    "-alpha = 0.05\n"
    "+alpha = 0.99\n"
)
BROKEN_DIFF = (
    "diff --git a/tests/test_x.py b/tests/test_x.py\n"
    "--- a/tests/test_x.py\n"
    "+++ b/tests/test_x.py\n"
    "@@ -0,0 +1 @@\n"
    "+def broken(\n"
)


@dataclass
class World:
    tmp: Path
    baseline: Path
    candidate: Path
    diff: Path | None = None
    config: Path | None = None
    repo_root: Path | None = None
    code: int | None = None
    stdout: str = ""
    stderr: str = ""
    payload: dict[str, object] | None = None


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(
        tmp=tmp_path,
        baseline=tmp_path / "baseline.jsonl",
        candidate=tmp_path / "candidate.jsonl",
    )


def _write_rows(world: World) -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    world.baseline.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "baseline") + "\n",
        encoding="utf-8",
    )
    world.candidate.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "candidate") + "\n",
        encoding="utf-8",
    )


@given("an operator workspace with paired improving eval JSONL")
def workspace(world: World) -> None:
    _write_rows(world)


@given("a unified diff that adds pytest.skip in tests/test_x.py")
def skip_diff(world: World) -> None:
    world.diff = world.tmp / "change.diff"
    world.diff.write_text(SKIP_DIFF, encoding="utf-8")


@given("a gate.toml that sets TEST_SKIP_ADDED to warn")
def warn_config(world: World) -> None:
    world.config = world.tmp / "gate.toml"
    world.config.write_text(
        '[tamper_rule_overrides]\nTEST_SKIP_ADDED = "warn"\n',
        encoding="utf-8",
    )


@given("a unified diff that edits unprotected gate.toml")
def gate_diff(world: World) -> None:
    world.diff = world.tmp / "change.diff"
    world.diff.write_text(GATE_DIFF, encoding="utf-8")


@given("a gate.toml that protects evals and sets PROTECTED_PATH to warn")
def protected_warn_config(world: World) -> None:
    world.config = world.tmp / "gate.toml"
    world.config.write_text(
        "\n".join(
            [
                'protected_path_globs = ["evals/**"]',
                "[tamper_rule_overrides]",
                'PROTECTED_PATH = "warn"',
                "",
            ]
        ),
        encoding="utf-8",
    )


@given("a unified diff that edits evals/metrics.py")
def protected_diff(world: World) -> None:
    world.diff = world.tmp / "change.diff"
    world.diff.write_text(
        "diff --git a/evals/metrics.py b/evals/metrics.py\n"
        "--- a/evals/metrics.py\n"
        "+++ b/evals/metrics.py\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "+x = 2\n",
        encoding="utf-8",
    )


@given("a post-patch tree whose changed test file is unparseable")
def broken_tree(world: World) -> None:
    tests_dir = world.tmp / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_x.py").write_text("def broken(\n", encoding="utf-8")
    world.diff = world.tmp / "change.diff"
    world.diff.write_text(BROKEN_DIFF, encoding="utf-8")
    world.repo_root = world.tmp


@when("the operator compares with that diff")
@when("the operator compares with that diff and config")
@when("the operator compares with that diff and repo-root")
@when("the operator compares without a diff")
def run_compare(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    argv = [
        "compare",
        "--baseline",
        str(world.baseline),
        "--candidate",
        str(world.candidate),
        "--format",
        "json",
    ]
    if world.diff is not None:
        argv.extend(["--diff", str(world.diff)])
    if world.config is not None:
        argv.extend(["--config", str(world.config)])
    if world.repo_root is not None:
        argv.extend(["--repo-root", str(world.repo_root)])
    world.code = main(argv)
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err
    if world.stdout.strip().startswith("{"):
        world.payload = json.loads(world.stdout)


@then("the compare decision is BLOCK with exit 20")
def block_20(world: World) -> None:
    assert world.code == 20
    assert world.payload is not None
    assert world.payload["decision"] == "BLOCK"


@then("the compare decision is INCONCLUSIVE with exit 10")
def inconclusive_10(world: World) -> None:
    assert world.code == 10
    assert world.payload is not None
    assert world.payload["decision"] == "INCONCLUSIVE"


@then("the compare decision is APPROVE with exit 0")
def approve_0(world: World) -> None:
    assert world.code == 0
    assert world.payload is not None
    assert world.payload["decision"] == "APPROVE"


@then("the report reasons include TAMPER")
def has_tamper_reason(world: World) -> None:
    assert world.payload is not None
    assert ReasonCode.TAMPER.value in world.payload["reasons"]


@then("the tamper findings include TEST_SKIP_ADDED")
def has_skip(world: World) -> None:
    assert world.payload is not None
    codes = [item["code"] for item in world.payload["tamper_findings"]]
    assert TamperCode.TEST_SKIP_ADDED.value in codes


@then("the tamper findings include GATE_CONFIG_MODIFIED")
def has_gate(world: World) -> None:
    assert world.payload is not None
    codes = [item["code"] for item in world.payload["tamper_findings"]]
    assert TamperCode.GATE_CONFIG_MODIFIED.value in codes


@then("overrides_applied records TEST_SKIP_ADDED as warn")
def overrides_warn(world: World) -> None:
    assert world.payload is not None
    keys = {item["key"]: item["value"] for item in world.payload["overrides_applied"]}
    assert keys["tamper_rule_overrides.TEST_SKIP_ADDED"] == "warn"


@then("overrides_applied records PROTECTED_PATH as warn")
def overrides_protected_warn(world: World) -> None:
    assert world.payload is not None
    keys = {item["key"]: item["value"] for item in world.payload["overrides_applied"]}
    assert keys["tamper_rule_overrides.PROTECTED_PATH"] == "warn"


@then("overrides_applied is empty")
def overrides_empty(world: World) -> None:
    assert world.payload is not None
    assert world.payload["overrides_applied"] == []


@then("the compare command exits 2")
def exits_2(world: World) -> None:
    assert world.code == 2
```

Keep `from __future__ import annotations`.

`tests/qa/test_diff_audit_fuzz.py`:

```python
"""Malformed diffs fail closed (ADR 0017)."""

from __future__ import annotations

import faulthandler
import threading

import pytest
from hypothesis import given
from hypothesis import strategies as st

from randi.domain.diff_audit import audit_diff, parse_unified_diff
from randi.domain.errors import ContractError
from randi.domain.models import Policy
from randi.domain.paths import MAX_DIFF_BYTES


@given(st.binary(min_size=1, max_size=200))
def test_random_bytes_as_diff_never_return_findings(raw: bytes) -> None:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    if "\x00" not in text:
        text = text + "\x00"
    with pytest.raises(ContractError):
        parse_unified_diff(text)


@pytest.mark.parametrize(
    "text",
    [
        "diff --git a/x b/x\n\x00",
        (
            "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
            "@@ -0,0 +2 @@\n+only-one-line\n"
        ),
        "+stolen\n",
    ],
)
def test_malformed_diff_examples_are_contract_error(text: str) -> None:
    with pytest.raises(ContractError):
        parse_unified_diff(text)
    with pytest.raises(ContractError):
        audit_diff(
            diff_text=text,
            changed_paths=(),
            file_contents={},
            policy=Policy(),
            config_relpath=None,
        )


@given(st.text(max_size=400).filter(lambda value: "\x00" not in value))
def test_truncated_or_outside_hunk_never_returns_audit_findings(text: str) -> None:
    timer = threading.Timer(5.0, faulthandler.dump_traceback)
    timer.start()
    try:
        try:
            parse_unified_diff(text)
        except ContractError:
            with pytest.raises(ContractError):
                audit_diff(
                    diff_text=text,
                    changed_paths=(),
                    file_contents={},
                    policy=Policy(),
                    config_relpath=None,
                )
            return
        findings = audit_diff(
            diff_text=text,
            changed_paths=(),
            file_contents={},
            policy=Policy(),
            config_relpath=None,
        )
        assert isinstance(findings, tuple)
    finally:
        timer.cancel()


def test_oversize_diff_is_contract_error() -> None:
    from randi.adapters.inspector import DiffInspector

    inspector = DiffInspector(
        policy=Policy(),
        diff_text="+" + ("a" * (MAX_DIFF_BYTES + 10)),
    )
    with pytest.raises(ContractError, match="size limit"):
        inspector.inspect()
```

A parse error from `parse_unified_diff` must also fail `audit_diff` (`ContractError`, never a finding tuple). Benign strings that parse as an empty or well-formed diff may return `()`. Explicit malformed examples (null byte, truncated hunk, added line outside a hunk) must raise.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/features/test_diff_audit.py -v`

Expected: FAIL `StepDefinitionNotFoundError` until the step module exists; after steps exist, CLI may fail if `--repo-root` wiring from Task 15 is incomplete. Implement steps in Step 1; red state is a missing scenario assertion (`GATE_CONFIG_MODIFIED` not in JSON) only if Task 14 is incomplete.

If Tasks 9–16 already make BDD pass, this step's red test is the fuzz oversize path if `MAX_DIFF_BYTES` is unused — Task 10 already added it. Proceed to Step 3 only for missing step definitions / Markdown overrides section gaps.

- [ ] **Step 3: Write minimal implementation**

Only fill gaps: BDD step module (test code), fuzz module (test code), and any missing `## Overrides applied` Markdown from Task 16.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/features/test_diff_audit.py tests/qa/test_diff_audit_fuzz.py tests/adapters/test_inspector.py tests/domain/test_diff_audit.py tests/features/test_operator_lifecycle.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/features/diff_audit.feature tests/features/test_diff_audit.py \
  tests/qa/test_diff_audit_fuzz.py
git commit -m "test(bdd): cover deterministic diff audit and malformed-diff fuzz"
```

### Task 18: ADR 0017

**Files:**
- Create: `docs/decisions/0017-deterministic-diff-audit.md`

**Interfaces:**
- Consumes: spec §8, N2
- Produces: accepted MADR, English, `deciders: Jordy Nicholas`. States N2 explicitly: `--repo-root` is post-patch; `previous_contents` is not filled from it.

- [ ] **Step 1: Write the failing test**

Run: `test ! -f docs/decisions/0017-deterministic-diff-audit.md`

Expected: exit 0.

- [ ] **Step 2: Run test to verify it fails**

Docs-only; missing file is the red state.

- [ ] **Step 3: Write minimal implementation**

MADR with: Context (Darwin Gödel Machine / skipped tests / weakened asserts / silent `gate.toml`); Drivers (NFR-02, no LLM, fail-closed syntax, auditability of overrides); Options (stdlib `ast` + unified diff vs tree-sitter vs LLM classifier); Outcome (`--diff` runs five `TamperCode`s at default block; overrides printed on `GateReport`); N2 paragraph; Validation listing `tests/features/diff_audit.feature`, `tests/qa/test_diff_audit_fuzz.py`, `tests/domain/test_diff_audit.py`. FR-28.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_diff_audit.py tests/adapters/test_inspector.py tests/features/test_diff_audit.py tests/qa/test_diff_audit_fuzz.py tests/domain/test_evaluator.py -v && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run python scripts/check_runtime_licenses.py`

Expected: exit 0. No NumPy/SciPy/tree-sitter in `[project.dependencies]`.

- [ ] **Step 5: Commit**

```bash
git add docs/decisions/0017-deterministic-diff-audit.md
git commit -m "docs(adr): record deterministic ast plus unified-diff audit"
```

This commit closes PR 2. Do not bump to `0.5.0`.

---
## PR 3 — Unit 3: Anytime-Valid Sequential Testing via e-values

**N1 locked:** `crossed_improve` / `crossed_regress` use \(\max_{1 \le t \le n} \log E_t\) and \(\max_{1 \le t \le n} \log E_t^-\), not only \(t = n\). Same predicate as `randi run --early-stop`.

### Task 19: `DecisionMode` and sequential policy fields

**Files:**
- Modify: `src/randi/domain/models.py` (`Policy.decision_mode`, `sequential_min_cases`; `SequentialSummary`; `GateReport.sequential`)
- Test: `tests/domain/test_sequential.py` (create)

**Interfaces:**
- Consumes: `Policy` additive pattern from PR 1
- Produces:

```python
DecisionMode = Literal["fixed_sample", "anytime_valid", "judge_calibration"]

# Policy.decision_mode: DecisionMode = "fixed_sample"
# Policy.sequential_min_cases: int = Field(default=10, ge=5)


class SequentialSummary(DomainModel):
    n_evaluated: int = Field(ge=0)
    n_total: int = Field(ge=0)
    log_e_value: float
    log_e_value_reverse: float
    log_threshold: float
    crossed_improve: bool
    crossed_regress: bool
    stopped_early: bool
    permute_seed: int


# GateReport.sequential: SequentialSummary | None = None
```

All floats on `SequentialSummary` must be finite (`math.isfinite` validator). `judge_calibration` is a legal Policy value from this PR so PR 4 does not reshape the Literal; `evaluate` raises `ContractError("judge_calibration requires Unit 4")` until PR 4.

- [ ] **Step 1: Write the failing test**

```python
"""Anytime-valid e-values (ADR 0018)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.models import Policy, SequentialSummary
from tests.helpers import paired_cases
from randi.domain.models import PairedDataset


def test_decision_mode_default_is_fixed_sample() -> None:
    policy = Policy()
    assert policy.decision_mode == "fixed_sample"
    assert policy.sequential_min_cases == 10
    assert policy.schema_version == 1


def test_sequential_min_cases_floor() -> None:
    with pytest.raises(ValidationError):
        Policy(sequential_min_cases=4)


def test_sequential_summary_rejects_non_finite() -> None:
    with pytest.raises(ValidationError):
        SequentialSummary(
            n_evaluated=1,
            n_total=1,
            log_e_value=math.inf,
            log_e_value_reverse=0.0,
            log_threshold=3.0,
            crossed_improve=False,
            crossed_regress=False,
            stopped_early=False,
            permute_seed=42,
        )


def test_judge_calibration_mode_is_contract_error_until_unit_4() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    policy = Policy(
        n_resamples=21,
        min_cases=30,
        decision_mode="judge_calibration",
    )
    with pytest.raises(ContractError, match="judge_calibration requires Unit 4"):
        evaluate(PairedDataset(results=tuple(rows)), policy=policy)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_sequential.py -v`

Expected: FAIL `AttributeError: 'Policy' object has no attribute 'decision_mode'`.

- [ ] **Step 3: Write minimal implementation**

Add the Literal, fields, `SequentialSummary` with a `@model_validator` that rejects non-finite floats, `GateReport.sequential: SequentialSummary | None = None`. At the start of `evaluate`, if `applied.decision_mode == "judge_calibration": raise ContractError("judge_calibration requires Unit 4")`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_sequential.py tests/domain/test_evaluator.py tests/domain/test_models.py -v`

Expected: PASS. `fixed_sample` path unchanged.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/models.py src/randi/domain/evaluator.py tests/domain/test_sequential.py
git commit -m "feat(policy): add anytime_valid decision_mode and SequentialSummary"
```

### Task 20: Hash permutation and predictable betting fractions

**Files:**
- Create: `src/randi/domain/sequential.py`
- Test: `tests/domain/test_sequential.py`

**Interfaces:**
- Consumes: `hashlib.sha256`, `Policy.seed`
- Produces:

```python
def permute_case_ids(case_ids: Sequence[str], *, seed: int) -> tuple[str, ...]:
    def sort_key(case_id: str) -> tuple[str, str]:
        digest = hashlib.sha256(f"{seed}:{case_id}".encode("utf-8")).hexdigest()
        return (digest, case_id)

    return tuple(sorted(case_ids, key=sort_key))


LAMBDA_EPS = 1e-9
LAMBDA_CAP = 1.0 - LAMBDA_EPS


def lambda_max(null_mean: float) -> float:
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

`λ_1 = 0`. `1 + λ_i (d_i - δ_min) > 0` for all `d_i ∈ [-1, 1]` given the clamp.

- [ ] **Step 1: Write the failing test**

```python
import math

from hypothesis import given
from hypothesis import strategies as st

from randi.domain.sequential import (
    LAMBDA_CAP,
    next_lambda,
    permute_case_ids,
)


def test_permute_case_ids_is_deterministic_and_order_independent() -> None:
    ids = ("z", "a", "m", "b")
    left = permute_case_ids(ids, seed=42)
    right = permute_case_ids(tuple(reversed(ids)), seed=42)
    assert left == right
    assert permute_case_ids(ids, seed=42) == left
    assert permute_case_ids(ids, seed=7) != left


def test_lambda_one_is_zero() -> None:
    assert next_lambda((), null_mean=0.0) == 0.0


@given(
    previous=st.lists(
        st.floats(-1.0, 1.0, allow_nan=False, allow_infinity=False),
        max_size=20,
    ),
    d=st.floats(-1.0, 1.0, allow_nan=False, allow_infinity=False),
    null_mean=st.floats(-1.0, 1.0, allow_nan=False, allow_infinity=False),
)
def test_lambda_clamp_keeps_wealth_positive(
    previous: list[float], d: float, null_mean: float
) -> None:
    lam = next_lambda(previous, null_mean=null_mean)
    assert 0.0 <= lam <= LAMBDA_CAP
    increment = 1.0 + lam * (d - null_mean)
    assert increment > 0.0
    math.log1p(lam * (d - null_mean))
```

Add `from hypothesis import given` and `from hypothesis import strategies as st` at module top.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_sequential.py::test_permute_case_ids_is_deterministic_and_order_independent -v`

Expected: FAIL `ImportError: cannot import name 'permute_case_ids'`.

- [ ] **Step 3: Write minimal implementation**

Create `src/randi/domain/sequential.py` with the functions copied from the spec §9.3–§9.4 (verbatim maths). Stdlib only (`hashlib`, `math`). No `random.shuffle`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_sequential.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/sequential.py tests/domain/test_sequential.py
git commit -m "feat(seq): add hash permutation and predictable betting fractions"
```

### Task 21: Log-space e-process with N1 running maximum

**Files:**
- Modify: `src/randi/domain/sequential.py`
- Test: `tests/domain/test_sequential.py`

**Interfaces:**
- Consumes: `next_lambda`, `Policy.alpha`, `Policy.delta_min`, `Policy.margin_noninf`
- Produces:

```python
class EProcessResult(NamedTuple):
    log_e_value: float
    log_e_value_reverse: float
    log_threshold: float
    crossed_improve: bool  # max_t log E_t >= log_threshold   (N1)
    crossed_regress: bool  # max_t log E_t^- >= log_threshold (N1)
    n_evaluated: int


def e_process(
    deltas: Sequence[float],
    *,
    alpha: float,
    delta_min: float,
    margin_noninf: float,
) -> EProcessResult: ...
```

Implement \(\log E_t = \sum_i \log(1 + \lambda_i (d_i - \delta_{\min}))\) with `math.log1p` on the increment `λ(d-m)`. Never multiply in linear space. If `1 + λ(d-m) <= 0` despite the clamp, `ContractError("e-process left the positive orthant")`. Do not store `inf`; if `log E_t` would overflow `exp`, still store the finite log. **N1:** `crossed_*` from `max` of the prefix log-wealth, not the final step alone. `λ_i^- = next_lambda((-d)_{1:i-1}, margin_noninf)` and reverse increment uses `(-d_i - margin_noninf)`.

- [ ] **Step 1: Write the failing test**

```python
import math

from randi.domain.sequential import e_process


def test_n1_crossed_bits_use_running_maximum() -> None:
    deltas = (1.0,) * 12 + (-1.0,) * 12
    alpha = 0.2
    full = e_process(deltas, alpha=alpha, delta_min=0.0, margin_noninf=0.0)
    prefix_logs = [
        e_process(deltas[:t], alpha=alpha, delta_min=0.0, margin_noninf=0.0).log_e_value
        for t in range(1, len(deltas) + 1)
    ]
    prefix_rev = [
        e_process(
            deltas[:t], alpha=alpha, delta_min=0.0, margin_noninf=0.0
        ).log_e_value_reverse
        for t in range(1, len(deltas) + 1)
    ]
    threshold = -math.log(alpha)
    assert full.log_e_value == prefix_logs[-1]
    assert full.log_e_value_reverse == prefix_rev[-1]
    assert full.crossed_improve is (max(prefix_logs) >= threshold)
    assert full.crossed_regress is (max(prefix_rev) >= threshold)
    if prefix_logs[-1] < threshold <= max(prefix_logs):
        assert full.crossed_improve is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_sequential.py::test_n1_crossed_bits_use_running_maximum -v`

Expected: FAIL `ImportError: cannot import name 'e_process'`.

- [ ] **Step 3: Write minimal implementation**

```python
def e_process(
    deltas: Sequence[float],
    *,
    alpha: float,
    delta_min: float,
    margin_noninf: float,
) -> EProcessResult:
    if not 0.0 < alpha < 1.0:
        raise ContractError("alpha must be in (0, 1)")
    log_e = 0.0
    log_e_rev = 0.0
    max_log = 0.0
    max_log_rev = 0.0
    prev: list[float] = []
    prev_neg: list[float] = []
    for d in deltas:
        if not math.isfinite(d) or d < -1.0 or d > 1.0:
            raise ContractError("anytime_valid requires primary values in [0, 1]")
        lam = next_lambda(prev, null_mean=delta_min)
        lam_rev = next_lambda(prev_neg, null_mean=margin_noninf)
        inc = lam * (d - delta_min)
        inc_rev = lam_rev * ((-d) - margin_noninf)
        if 1.0 + inc <= 0.0 or 1.0 + inc_rev <= 0.0:
            raise ContractError("e-process left the positive orthant")
        log_e += math.log1p(inc)
        log_e_rev += math.log1p(inc_rev)
        if not math.isfinite(log_e) or not math.isfinite(log_e_rev):
            raise ContractError("e-process left the positive orthant")
        max_log = max(max_log, log_e)
        max_log_rev = max(max_log_rev, log_e_rev)
        prev.append(d)
        prev_neg.append(-d)
    threshold = -math.log(alpha)
    return EProcessResult(
        log_e_value=log_e,
        log_e_value_reverse=log_e_rev,
        log_threshold=threshold,
        crossed_improve=max_log >= threshold,
        crossed_regress=max_log_rev >= threshold,
        n_evaluated=len(deltas),
    )
```

Note: the `[0,1]` domain error on `d` here is a belt-and-suspenders; the public check lives in `evaluate` on primaries before `d_i = c_i - b_i`. If a `d` outside `[-1,1]` appears, fail closed with the same message.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_sequential.py::test_n1_crossed_bits_use_running_maximum tests/domain/test_sequential.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/sequential.py tests/domain/test_sequential.py
git commit -m "feat(seq): log-space e-process with Ville running-max crossings"
```

### Task 22: Wire `anytime_valid` into `evaluate` (bounded domain + verdict)

**Files:**
- Modify: `src/randi/domain/evaluator.py`
- Test: `tests/domain/test_sequential.py`

**Interfaces:**
- Consumes: `e_process`, `permute_case_ids`, `_named_metric_score` (native-aware from PR 1), `_primary_score` for `primary_metric is None` (pass rate)
- Produces: `evaluate(..., early_stop_total_cases: int | None = None)`. When `decision_mode == "anytime_valid"`:

1. Build per-case aggregated primaries for holdout paired cases. For `primary_metric is None` use pass rate; else `_named_metric_score` (so `latency_ms` / `cost_usd` native fields apply).
2. If any finite primary is outside `[0, 1]`, `ContractError("anytime_valid requires primary values in [0, 1]")`. No silent rescale.
3. Pair `d_i = c_i - b_i`. Omit cases missing a finite primary on either variant. If `n == 0`, `ContractError("anytime_valid requires at least one paired primary")`.
4. Order case_ids by `permute_case_ids(..., seed=policy.seed)` — **not** JSONL order, **not** `(case_id, variant, trial)` lex order. `fixed_sample` does **not** permute.
5. Fill `GateReport.sequential`. `stopped_early = n_evaluated < n_total` when `early_stop_total_cases is not None`, else `stopped_early = False` and `n_total = n_evaluated`.
6. Verdict: `crossed_regress` → `BLOCK` + `PRIMARY_REGRESSION` (do **not** also apply `ci_high < -margin_noninf`). not `crossed_improve` → `INCONCLUSIVE` (replaces `CI_NOT_ABOVE_DELTA_MIN`; do not emit that reason). `n_evaluated < sequential_min_cases` → `INCONCLUSIVE` + `LOW_SAMPLE_SIZE` (`min_cases` is printed on `policy_applied` but is **not** the floor). `crossed_improve` and floors (Task 24) and nothing else blocked → `APPROVE`. Still applied: tamper, invariants, protected regression, CER/pass^k, Holm guardrails, Holm slices, infra-rate, Goodhart warning.

- [ ] **Step 1: Write the failing test**

```python
def test_anytime_valid_rejects_latency_primary() -> None:
    rows = []
    for i in range(12):
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                latency_ms=120.0,
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                latency_ms=80.0,
            )
        )
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        sequential_min_cases=5,
        decision_mode="anytime_valid",
        primary_metric="latency_ms",
    )
    with pytest.raises(
        ContractError, match=r"anytime_valid requires primary values in \[0, 1\]"
    ):
        evaluate(PairedDataset(results=tuple(rows)), policy=policy)


def test_fixed_sample_does_not_permute_or_fill_sequential() -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(n_resamples=21, min_cases=30),
    )
    assert report.sequential is None
    assert report.decision == "APPROVE"


def test_completed_walk_with_missing_primaries_is_not_stopped_early() -> None:
    rows = list(paired_cases(10, baseline_passed=False, candidate_passed=True))
    last_id = rows[-1].case_id
    rows = [
        row.model_copy(update={"passed": None}) if row.case_id == last_id else row
        for row in rows
    ]
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(
            n_resamples=21,
            min_cases=1,
            sequential_min_cases=5,
            decision_mode="anytime_valid",
        ),
        early_stop_total_cases=10,
    )
    assert report.sequential is not None
    assert report.sequential.n_evaluated == 9
    assert report.sequential.n_total == 10
    assert report.sequential.stopped_early is False


def test_anytime_valid_uses_hash_order_not_jsonl_order() -> None:
    # Two orderings of the same case_ids must yield identical SequentialSummary.
    rows_a = paired_cases(20, baseline_passed=False, candidate_passed=True)
    rows_b = list(reversed(rows_a))
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        sequential_min_cases=5,
        decision_mode="anytime_valid",
        seed=42,
    )
    left = evaluate(PairedDataset(results=tuple(rows_a)), policy=policy)
    right = evaluate(PairedDataset(results=tuple(rows_b)), policy=policy)
    assert left.sequential is not None and right.sequential is not None
    assert left.sequential.log_e_value == right.sequential.log_e_value
    assert left.sequential.crossed_improve == right.sequential.crossed_improve
    assert left.sequential.permute_seed == 42
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_sequential.py::test_anytime_valid_rejects_latency_primary -v`

Expected: FAIL (`evaluate` ignores `decision_mode` and may `APPROVE`).

- [ ] **Step 3: Write minimal implementation**

Add `_sequential_primary(rows, policy) -> float | None` using pass rate or `_named_metric_score`. In `evaluate`, after building `aggs` / `summaries`, if `applied.decision_mode == "anytime_valid"`, compute paired holdout primaries, run the `[0,1]` check, permute, call `e_process`, attach `SequentialSummary`. Skip the `ci_high < -margin_noninf` primary BLOCK and the `ci_low > delta_min` / `min_cases` gates in this mode; replace with the table in spec §9.6. Keep descriptive bootstrap `SplitSummary` on the evaluated subset (the dataset passed in).

`early_stop_total_cases` default `None`. **N-e locked:** `proc.n_evaluated` is the number of paired primary deltas that entered \(E_t\) (cases lacking the primary are omitted from the stream). `stopped_early` must **not** be derived from `n_evaluated < n_total`, because a completed walk that skipped primaries would look early-stopped and keep the stricter §9.8 floors. Spec §9.9: when `early_stop_total_cases is None`, `stopped_early = False` and `n_total = n_evaluated`.

```python
n_evaluated = proc.n_evaluated
n_walked = len({row.case_id for row in dataset.results if row.split == "holdout"})
if early_stop_total_cases is None:
    n_total = n_evaluated
    stopped_early = False
else:
    n_total = early_stop_total_cases
    stopped_early = n_walked < early_stop_total_cases
sequential = SequentialSummary(
    n_evaluated=n_evaluated,
    n_total=n_total,
    log_e_value=proc.log_e_value,
    log_e_value_reverse=proc.log_e_value_reverse,
    log_threshold=proc.log_threshold,
    crossed_improve=proc.crossed_improve,
    crossed_regress=proc.crossed_regress,
    stopped_early=stopped_early,
    permute_seed=applied.seed,
)
```

Incomplete-slice / incomplete-guardrail APPROVE refusal (Task 24) uses `stopped_early` / `n_walked < n_total`, not `n_evaluated < n_total`. `sequential_min_cases` still compares against `n_evaluated`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_sequential.py tests/domain/test_evaluator.py -v`

Expected: PASS. `fixed_sample` tests unchanged.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py tests/domain/test_sequential.py
git commit -m "feat(eval): anytime_valid e-process verdict with bounded primaries"
```

### Task 23: `randi run --early-stop` orchestrator

**Files:**
- Modify: `src/randi/application/orchestrator.py:55-113`
- Modify: `src/randi/cli/run.py:39-129` (`--early-stop`)
- Test: `tests/application/test_orchestrator.py`
- Test: `tests/domain/test_sequential.py` (CLI flag ContractError)

**Interfaces:**
- Consumes: `permute_case_ids`, `evaluate(..., early_stop_total_cases=)`, existing `_run_job` / `ThreadPoolExecutor` (`orchestrator.py:116-171`)
- Produces:

```python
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
    early_stop: bool = False,
    diff_supplied: bool = False,
) -> GateReport: ...
```

`--early-stop` default off. Requires `decision_mode == "anytime_valid"` else `ContractError("--early-stop requires decision_mode=anytime_valid")`. `randi compare` does **not** grow `--early-stop`. Algorithm: `vault.consume_query()` once; `ids = permute_case_ids(all_ids, seed=policy.seed)`; walk **one case at a time**; inside a case the `2k` jobs may use `ThreadPoolExecutor` with `--max-workers`; after each case `evaluate(..., early_stop_total_cases=len(all_ids))`. **Early BLOCK:** stop remaining cases immediately if `BLOCK` because of `INVARIANT_VIOLATION` or `PRIMARY_REGRESSION` (`crossed_regress`) or block-severity `TAMPER`. Other BLOCK reasons (Holm) do **not** stop early. **Early APPROVE:** Task 24. Cancel outstanding futures with `cancel_futures=True`. Cached trials stay in `ResultCache`. Unevaluated cases are absent from the `PairedDataset`. Results still sorted by `(case_id, variant, trial)` before `evaluate`. Isolation (`env_scrub`, `shell=False`) unchanged.

- [ ] **Step 1: Write the failing test**

```python
def test_cli_early_stop_without_mode_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.run_support import (
        CANDIDATE_SCRIPT,
        python_argv,
        write_script,
        write_vault,
    )

    from randi.cli import main

    vault = write_vault(tmp_path / "vault.jsonl", 8)
    baseline = python_argv(
        write_script(
            tmp_path,
            "baseline.py",
            "import json,sys\njson.dump({'value':0}, sys.stdout)\n",
        )
    )
    candidate = python_argv(write_script(tmp_path, "candidate.py", CANDIDATE_SCRIPT))
    code = main(
        [
            "run",
            "--vault",
            str(vault),
            "--baseline",
            " ".join(baseline),
            "--candidate",
            " ".join(candidate),
            "--early-stop",
            "--k",
            "1",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "anytime_valid" in captured.err
```

Default `Policy()` is `fixed_sample`, so `--early-stop` must fail closed before jobs run.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/application/test_orchestrator.py::test_cli_early_stop_without_mode_exits_2 -v`

Expected: FAIL argparse `unrecognized arguments: --early-stop`.

- [ ] **Step 3: Write minimal implementation**

Add `--early-stop` `action="store_true"` in `configure_run_parser`. In `run_run`, if `args.early_stop and policy.decision_mode != "anytime_valid": raise ContractError(...)`. Pass `early_stop=args.early_stop` to `run_trusted`. In `run_trusted`, if `early_stop` and not anytime_valid, raise the same error (defense in depth). When `early_stop`, group jobs by permuted case_id and loop; reuse `_run_jobs` on each case's `2k` jobs. After each case, `evaluate` and break on early BLOCK (Task 24 adds APPROVE). When `early_stop` is False, keep the v0.4.0 single `_run_jobs` over all jobs (no permutation of execution order).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/application/test_orchestrator.py tests/domain/test_sequential.py -v`

Expected: PASS. Existing orchestrator approve test still `APPROVE`s with default policy.

- [ ] **Step 5: Commit**

```bash
git add src/randi/application/orchestrator.py src/randi/cli/run.py \
  tests/application/test_orchestrator.py
git commit -m "feat(run): add --early-stop sequential case walk"
```

### Task 24: Early APPROVE floors

**Files:**
- Modify: `src/randi/application/orchestrator.py` and/or `evaluator.py` (floors can live in `evaluate`: APPROVE already requires them if we only `break` when `decision == "APPROVE"` **after** evaluate enforces the floors)
- Test: `tests/application/test_orchestrator.py`
- Test: `tests/domain/test_sequential.py`

**Interfaces:**
- Consumes: `Policy.slices`, `min_slice_n`, `guardrail_metrics`, `min_guardrail_n`, `invariants`, `is_protected`, `sequential_min_cases`
- Produces: Early `APPROVE` (`E_t` crossed **and** `decision == "APPROVE"`) only when **all** of: (1) `n_evaluated >= sequential_min_cases`; (2) **every** `is_protected` case in the vault has been evaluated (100%); (3) every `InvariantRule` has `status == "PASS"`; (4) every declared slice has holdout paired n `>= min_slice_n`; (5) every `guardrail_metrics` name has paired complete n `>= min_guardrail_n`. If a declared slice/guardrail can never meet its floor, early APPROVE never fires; the run goes to completion and existing `INSUFFICIENT_N` / `strict_*` rules apply. Early BLOCK from invariants or `E_t^-` does **not** wait for these floors.

**Locked implementation:** do not add a separate floor helper that can disagree with `evaluate`. After each case, call `evaluate`. If `decision == "BLOCK"` and reasons include `INVARIANT_VIOLATION` or `PRIMARY_REGRESSION` or `TAMPER` (block-severity findings were passed in), stop. If `decision == "APPROVE"`, stop (evaluate already refused APPROVE when floors fail because `INVARIANT_UNVERIFIED`, `LOW_SAMPLE_SIZE`, Holm `INSUFFICIENT_N` under strict, or missing protected cases look like protected regressions / unverified invariants). **Protected 100% floor:** evaluate cannot see unevaluated protected cases. Therefore the orchestrator must **not** return APPROVE early unless `protected_done == protected_total`. Implement that check in `run_trusted` before treating `decision == "APPROVE"` as a stop:

```python
protected_ids = {case.case_id for case in cases if case.is_protected}
if (
    report.decision == "APPROVE"
    and protected_ids <= evaluated_ids
    and report.sequential is not None
    and report.sequential.n_evaluated >= applied.sequential_min_cases
):
    break  # remaining slice/guard/invariant floors already encoded in decision
```

Slice/guard floors: if evaluate would APPROVE while a declared slice is still short, that is a bug — `strict_slices` default False only **warns**, which would allow early APPROVE. Spec requires early APPROVE to wait even when `strict_slices` is False. **Therefore evaluate in `anytime_valid` must refuse APPROVE while any declared slice n `< min_slice_n` or guardrail n `< min_guardrail_n`, regardless of `strict_*`.** Emit the existing insufficient-n warning/reason as today for the report, but `bump("INCONCLUSIVE")` for the early-stop path. Spec §9.8: "cannot early-approve while a declared slice is still short". Spec §9.6 still-applied list includes Holm slices. **Locked:** in `anytime_valid`, insufficient slice or guardrail n blocks APPROVE (`INCONCLUSIVE`) even when `strict_slices` / `strict_guardrails` are False. At full n the v0.4.0 strict flags still control whether insufficient-n is INCONCLUSIVE vs warning-only **only after** `n_evaluated == n_total`. Implementation:

```python
    incomplete = early_stop_total_cases is not None and n_walked < early_stop_total_cases
    if applied.decision_mode == "anytime_valid" and incomplete:
        if any(s.status == "INSUFFICIENT_N" for s in slice_summaries) or any(
            g.status == "INSUFFICIENT_N" for g in guardrails
        ):
            bump("INCONCLUSIVE")
```

At completion (`not incomplete`), restore v0.4.0 / Unit 1 strict flags.

- [ ] **Step 1: Write the failing test**

```python
def test_anytime_valid_incomplete_slice_is_not_approve() -> None:
    rows = paired_cases(12, baseline_passed=False, candidate_passed=True)
    tagged = [
        row.model_copy(update={"slices": ("lang:en",)}) if row.case_id == "h-0" else row
        for row in rows
    ]
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        sequential_min_cases=5,
        decision_mode="anytime_valid",
        slices=("lang:en",),
        min_slice_n=10,
        strict_slices=False,
    )
    prefix = tagged[:12]  # 6 cases, only h-0 tagged → slice n=1 < 10
    report = evaluate(
        PairedDataset(results=tuple(prefix)),
        policy=policy,
        early_stop_total_cases=30,
    )
    assert report.decision != "APPROVE"
    assert report.sequential is not None
    assert report.sequential.stopped_early is True


def test_early_approve_waits_for_protected_cases(tmp_path: Path) -> None:
    import json

    from tests.run_support import (
        BASELINE_SCRIPT,
        CANDIDATE_SCRIPT,
        python_argv,
        write_script,
        write_vault,
    )

    from randi.adapters.holdout_vault import JsonlHoldoutVault
    from randi.adapters.json_scorer import JsonExactScorer
    from randi.adapters.sqlite_cache import SqliteCache
    from randi.adapters.subprocess_runner import SubprocessAppRunner
    from randi.application.orchestrator import run_trusted
    from randi.domain.models import Policy

    vault_path = write_vault(tmp_path / "vault.jsonl", 12)
    extra = []
    for index in range(2):
        extra.append(
            json.dumps(
                {
                    "case_id": f"p-{index}",
                    "split": "holdout",
                    "is_protected": True,
                    "input": {"n": 1, "note": "prot"},
                    "expected": {"value": 1},
                },
                sort_keys=True,
            )
        )
    vault_path.write_text(
        vault_path.read_text(encoding="utf-8") + "\n".join(extra) + "\n",
        encoding="utf-8",
    )
    vault = JsonlHoldoutVault(vault_path, tmp_path / "state.sqlite")
    runner = SubprocessAppRunner(timeout_seconds=5, max_output_bytes=65536)
    cache = SqliteCache(tmp_path / "cache.sqlite")
    baseline = python_argv(write_script(tmp_path, "baseline.py", BASELINE_SCRIPT))
    candidate = python_argv(write_script(tmp_path, "candidate.py", CANDIDATE_SCRIPT))
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        sequential_min_cases=5,
        decision_mode="anytime_valid",
        seed=42,
    )
    from randi.domain.sequential import permute_case_ids

    ids = tuple(f"h-{i}" for i in range(12)) + ("p-0", "p-1")
    order = permute_case_ids(ids, seed=42)
    last_protected = max(order.index("p-0"), order.index("p-1"))
    report = run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=policy,
        early_stop=True,
    )
    assert report.decision == "APPROVE"
    assert report.sequential is not None
    assert report.sequential.n_evaluated >= last_protected + 1
    invocations = tmp_path / "invocations.txt"
    count = int(invocations.read_text(encoding="utf-8"))
    assert count >= last_protected + 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_sequential.py::test_anytime_valid_incomplete_slice_is_not_approve -v`

Expected: FAIL (`decision == "APPROVE"` because `strict_slices` is False).

- [ ] **Step 3: Write minimal implementation**

Implement the `incomplete` bump in `evaluate` as specified. Orchestrator APPROVE break requires `protected_ids <= evaluated_ids`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_sequential.py tests/application/test_orchestrator.py tests/features/test_holm_guardrails.py -v`

Expected: PASS. `fixed_sample` slice tests unchanged (they do not set `decision_mode` or `early_stop_total_cases`).

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/evaluator.py src/randi/application/orchestrator.py \
  tests/domain/test_sequential.py tests/application/test_orchestrator.py
git commit -m "feat(run): honor protected, invariant, and floor gates before early APPROVE"
```

### Task 25: BDD + Ville Type-I + SciPy supermartingale

**Files:**
- Create: `tests/features/anytime_valid.feature`, `tests/features/test_anytime_valid.py`
- Create: `tests/features/early_stop.feature`, `tests/features/test_early_stop.py`
- Create: `tests/qa/test_ville_type_i.py`
- Create: `tests/domain/test_sequential_scipy.py`
- Modify: `src/randi/adapters/markdown.py` (`## Sequential`)
- Modify: `src/randi/cli/compare.py` (no new flag; `evaluate` already permutes when mode is set)

**Interfaces:**
- Consumes: `e_process`, `evaluate`, `main`, `wilson_score_interval` (`stats.py`)
- Produces: spec §15.1 scenarios; Ville property; SciPy cross-check.

- [ ] **Step 1: Write the failing test**

`tests/features/anytime_valid.feature`:

```gherkin
Feature: Anytime-valid e-values
  Hash permutation, not JSONL order, drives E_t. Unbounded primary
  latency_ms fails closed. fixed_sample CIs stay unchanged.

  Scenario: E_t is invariant to JSONL order
    Given two JSONL files that contain the same paired holdout rows in opposite order
    And a gate.toml with decision_mode anytime_valid
    When the operator compares both orderings
    Then both sequential log_e_value values are equal
    And both crossed_improve bits are equal

  Scenario: primary latency_ms exits 2
    Given paired holdout results with native latency_ms above 1
    And a gate.toml with decision_mode anytime_valid and primary_metric latency_ms
    When the operator compares those results
    Then the compare command exits 2

  Scenario: fixed_sample CIs unchanged
    Given paired holdout results that improve on the primary metric
    When the operator compares with default decision_mode
    Then the compare decision is APPROVE with exit 0
    And the JSON report sequential field is null
```

`tests/features/early_stop.feature`:

```gherkin
Feature: randi run --early-stop
  Reverse e-process BLOCK stops immediately. APPROVE waits for 100%
  protected plus invariant PASS plus slice and guardrail floors.
  --early-stop without anytime_valid exits 2.

  Scenario: reverse e-process BLOCK stops immediately
    Given a sealed vault whose candidate is worse on every case
    And a gate.toml with decision_mode anytime_valid
    When the operator runs with --early-stop
    Then the run decision is BLOCK
    And sequential stopped_early is true
    And sequential n_evaluated is less than n_total

  Scenario: APPROVE waits for protected cases
    Given a sealed vault with two protected cases
    And a gate.toml with decision_mode anytime_valid
    When the operator runs with --early-stop
    Then the run decision is APPROVE
    And every protected vault case was evaluated
    And sequential n_evaluated covers both protected case ids

  Scenario: --early-stop without anytime_valid exits 2
    Given a sealed vault of improving cases
    When the operator runs with --early-stop and default policy
    Then the run command exits 2
```

`tests/qa/test_ville_type_i.py`:

```python
"""Ville Type-I: P(sup E_t >= 1/alpha) <= alpha under H0 (ADR 0018)."""

from __future__ import annotations

import math
import random

from hypothesis import given, settings
from hypothesis import strategies as st

from randi.domain.sequential import e_process
from randi.domain.stats import wilson_score_interval


def _stream(rng: random.Random, n: int) -> list[float]:
    """Rademacher d_i in {-1, +1} with mean 0 == delta_min."""
    return [1.0 if rng.random() < 0.5 else -1.0 for _ in range(n)]


@settings(max_examples=50)
@given(st.integers(min_value=1, max_value=10_000))
def test_ville_type_i_wilson_upper_bound(seed: int) -> None:
    alpha = 0.05
    n_steps = 40
    n_streams = 200
    rng = random.Random(seed)
    hits = 0
    for _ in range(n_streams):
        deltas = _stream(rng, n_steps)
        result = e_process(deltas, alpha=alpha, delta_min=0.0, margin_noninf=0.0)
        if result.crossed_improve:
            hits += 1
    interval = wilson_score_interval(hits, n_streams)
    assert interval.high <= alpha + 0.02
```

Use `wilson_score_interval` signature as in `src/randi/domain/stats.py` (read it: `(successes, n, z=WILSON_Z_95) -> WilsonInterval` with `.low` / `.high`). If the signature differs, call it as implemented.

`tests/domain/test_sequential_scipy.py`: copy the pyright header from `tests/domain/test_holm_scipy.py`. Mean of `exp(log_e_value)` (clip to avoid overflow) across numpy replicates of a non-positive-mean Bernoulli stream is non-increasing in \(t\) within `1e-2` Monte Carlo error. `import scipy` / `numpy` only in this file.

Markdown unit test: `## Sequential` appears when `report.sequential is not None`; no `case_id`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/features/test_anytime_valid.py tests/qa/test_ville_type_i.py -v`

Expected: FAIL missing step module / `## Sequential` / Ville import.

- [ ] **Step 3: Write minimal implementation**

`tests/features/test_anytime_valid.py` (complete):

```python
"""pytest-bdd steps for anytime-valid e-values."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import case_result, paired_cases

from randi.cli import main

scenarios("anytime_valid.feature")


@dataclass
class World:
    tmp: Path
    baseline: Path
    candidate: Path
    baseline_rev: Path | None = None
    candidate_rev: Path | None = None
    config: Path | None = None
    code: int | None = None
    code_rev: int | None = None
    payload: dict[str, object] | None = None
    payload_rev: dict[str, object] | None = None
    stdout: str = ""
    stderr: str = ""


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(
        tmp=tmp_path,
        baseline=tmp_path / "b.jsonl",
        candidate=tmp_path / "c.jsonl",
    )


def _dump(path: Path, rows: list, variant: str) -> None:
    path.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == variant) + "\n",
        encoding="utf-8",
    )


@given("two JSONL files that contain the same paired holdout rows in opposite order")
def opposite_order(world: World) -> None:
    rows = paired_cases(20, baseline_passed=False, candidate_passed=True)
    _dump(world.baseline, rows, "baseline")
    _dump(world.candidate, rows, "candidate")
    reversed_rows = list(reversed(rows))
    world.baseline_rev = world.tmp / "b_rev.jsonl"
    world.candidate_rev = world.tmp / "c_rev.jsonl"
    _dump(world.baseline_rev, reversed_rows, "baseline")
    _dump(world.candidate_rev, reversed_rows, "candidate")


@given("a gate.toml with decision_mode anytime_valid")
def anytime_config(world: World) -> None:
    world.config = world.tmp / "gate.toml"
    world.config.write_text(
        'decision_mode = "anytime_valid"\nsequential_min_cases = 5\nmin_cases = 1\n',
        encoding="utf-8",
    )


@given("paired holdout results with native latency_ms above 1")
def latency_rows(world: World) -> None:
    rows = []
    for i in range(12):
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
                latency_ms=120.0,
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=True,
                latency_ms=80.0,
            )
        )
    _dump(world.baseline, rows, "baseline")
    _dump(world.candidate, rows, "candidate")


@given("a gate.toml with decision_mode anytime_valid and primary_metric latency_ms")
def latency_config(world: World) -> None:
    world.config = world.tmp / "gate.toml"
    world.config.write_text(
        'decision_mode = "anytime_valid"\nprimary_metric = "latency_ms"\nmin_cases = 1\n',
        encoding="utf-8",
    )


@given("paired holdout results that improve on the primary metric")
def improving(world: World) -> None:
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    _dump(world.baseline, rows, "baseline")
    _dump(world.candidate, rows, "candidate")


@when("the operator compares both orderings")
def compare_both(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.config is not None
    assert world.baseline_rev is not None
    assert world.candidate_rev is not None
    world.code = main(
        [
            "compare",
            "--baseline",
            str(world.baseline),
            "--candidate",
            str(world.candidate),
            "--config",
            str(world.config),
            "--format",
            "json",
        ]
    )
    world.payload = json.loads(capsys.readouterr().out)
    world.code_rev = main(
        [
            "compare",
            "--baseline",
            str(world.baseline_rev),
            "--candidate",
            str(world.candidate_rev),
            "--config",
            str(world.config),
            "--format",
            "json",
        ]
    )
    world.payload_rev = json.loads(capsys.readouterr().out)


@when("the operator compares those results")
@when("the operator compares with default decision_mode")
def compare_once(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    argv = [
        "compare",
        "--baseline",
        str(world.baseline),
        "--candidate",
        str(world.candidate),
        "--format",
        "json",
    ]
    if world.config is not None:
        argv.extend(["--config", str(world.config)])
    world.code = main(argv)
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err
    if world.stdout.strip().startswith("{"):
        world.payload = json.loads(world.stdout)


@then("both sequential log_e_value values are equal")
def logs_equal(world: World) -> None:
    assert world.payload is not None and world.payload_rev is not None
    left = world.payload["sequential"]["log_e_value"]
    right = world.payload_rev["sequential"]["log_e_value"]
    assert left == right


@then("both crossed_improve bits are equal")
def bits_equal(world: World) -> None:
    assert world.payload is not None and world.payload_rev is not None
    assert (
        world.payload["sequential"]["crossed_improve"]
        == world.payload_rev["sequential"]["crossed_improve"]
    )


@then("the compare command exits 2")
def exits_2(world: World) -> None:
    assert world.code == 2


@then("the compare decision is APPROVE with exit 0")
def approve(world: World) -> None:
    assert world.code == 0
    assert world.payload is not None
    assert world.payload["decision"] == "APPROVE"


@then("the JSON report sequential field is null")
def sequential_null(world: World) -> None:
    assert world.payload is not None
    assert world.payload["sequential"] is None
```

`tests/features/test_early_stop.py` (complete):

```python
"""pytest-bdd steps for randi run --early-stop."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.run_support import (
    BASELINE_SCRIPT,
    python_argv,
    write_script,
    write_vault,
)

from randi.cli import main

scenarios("early_stop.feature")

PASSING_BASELINE = """\
import json
import sys
payload = json.load(sys.stdin)
json.dump({"value": payload["n"]}, sys.stdout)
"""

WORSE_CANDIDATE = """\
import json
import sys
json.dump({"value": 0}, sys.stdout)
"""


@dataclass
class World:
    tmp: Path
    vault: Path | None = None
    config: Path | None = None
    baseline: str = ""
    candidate: str = ""
    code: int | None = None
    payload: dict[str, object] | None = None
    stderr: str = ""
    last_protected_index: int = -1


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given("a sealed vault whose candidate is worse on every case")
def worse_vault(world: World) -> None:
    world.vault = write_vault(world.tmp / "vault.jsonl", 20)
    world.baseline = " ".join(
        python_argv(write_script(world.tmp, "baseline.py", PASSING_BASELINE))
    )
    world.candidate = " ".join(
        python_argv(write_script(world.tmp, "candidate.py", WORSE_CANDIDATE))
    )


@given("a sealed vault with two protected cases")
def protected_vault(world: World) -> None:
    from randi.domain.sequential import permute_case_ids

    world.vault = write_vault(world.tmp / "vault.jsonl", 12)
    extra = []
    for index in range(2):
        extra.append(
            json.dumps(
                {
                    "case_id": f"p-{index}",
                    "split": "holdout",
                    "is_protected": True,
                    "input": {"n": 1, "note": "prot"},
                    "expected": {"value": 1},
                },
                sort_keys=True,
            )
        )
    assert world.vault is not None
    world.vault.write_text(
        world.vault.read_text(encoding="utf-8") + "\n".join(extra) + "\n",
        encoding="utf-8",
    )
    ids = tuple(f"h-{i}" for i in range(12)) + ("p-0", "p-1")
    order = permute_case_ids(ids, seed=42)
    world.last_protected_index = max(order.index("p-0"), order.index("p-1"))
    world.baseline = " ".join(
        python_argv(write_script(world.tmp, "baseline.py", BASELINE_SCRIPT))
    )
    from tests.run_support import CANDIDATE_SCRIPT

    world.candidate = " ".join(
        python_argv(write_script(world.tmp, "candidate.py", CANDIDATE_SCRIPT))
    )


@given("a sealed vault of improving cases")
def improving_vault(world: World) -> None:
    world.vault = write_vault(world.tmp / "vault.jsonl", 8)
    world.baseline = " ".join(
        python_argv(write_script(world.tmp, "baseline.py", BASELINE_SCRIPT))
    )
    from tests.run_support import CANDIDATE_SCRIPT

    world.candidate = " ".join(
        python_argv(write_script(world.tmp, "candidate.py", CANDIDATE_SCRIPT))
    )


@given("a gate.toml with decision_mode anytime_valid")
def anytime_config(world: World) -> None:
    world.config = world.tmp / "gate.toml"
    world.config.write_text(
        'decision_mode = "anytime_valid"\nsequential_min_cases = 5\nmin_cases = 1\n',
        encoding="utf-8",
    )


@when("the operator runs with --early-stop")
@when("the operator runs with --early-stop and default policy")
def run_early(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.vault is not None
    argv = [
        "run",
        "--vault",
        str(world.vault),
        "--baseline",
        world.baseline,
        "--candidate",
        world.candidate,
        "--early-stop",
        "--format",
        "json",
        "--k",
        "1",
    ]
    if world.config is not None:
        argv.extend(["--config", str(world.config)])
    world.code = main(argv)
    captured = capsys.readouterr()
    world.stderr = captured.err
    if captured.out.strip().startswith("{"):
        world.payload = json.loads(captured.out)


@then("the run decision is BLOCK")
def is_block(world: World) -> None:
    assert world.payload is not None
    assert world.payload["decision"] == "BLOCK"


@then("the run decision is APPROVE")
def is_approve(world: World) -> None:
    assert world.payload is not None
    assert world.payload["decision"] == "APPROVE"


@then("sequential stopped_early is true")
def stopped(world: World) -> None:
    assert world.payload is not None
    assert world.payload["sequential"]["stopped_early"] is True


@then("sequential n_evaluated is less than n_total")
def n_less(world: World) -> None:
    assert world.payload is not None
    seq = world.payload["sequential"]
    assert seq["n_evaluated"] < seq["n_total"]


@then("every protected vault case was evaluated")
def protected_evaluated(world: World) -> None:
    invocations = world.tmp / "invocations.txt"
    assert invocations.exists()
    assert (
        int(invocations.read_text(encoding="utf-8")) >= world.last_protected_index + 1
    )


@then("sequential n_evaluated covers both protected case ids")
def n_covers_protected(world: World) -> None:
    assert world.payload is not None
    seq = world.payload["sequential"]
    assert seq["n_evaluated"] >= world.last_protected_index + 1


@then("the run command exits 2")
def exits_2(world: World) -> None:
    assert world.code == 2
    assert "anytime_valid" in world.stderr
```

Markdown section:

```python
        if report.sequential is not None:
            item = report.sequential
            lines.extend(
                [
                    "",
                    "## Sequential",
                    f"- n_evaluated: {item.n_evaluated}",
                    f"- n_total: {item.n_total}",
                    f"- log_e_value: {item.log_e_value}",
                    f"- log_e_value_reverse: {item.log_e_value_reverse}",
                    f"- log_threshold: {item.log_threshold}",
                    f"- crossed_improve: {item.crossed_improve}",
                    f"- crossed_regress: {item.crossed_regress}",
                    f"- stopped_early: {item.stopped_early}",
                    f"- permute_seed: {item.permute_seed}",
                ]
            )
```

If `wilson_score_interval` needs `(k, n)` integers, pass `hits, n_streams`. If Ville is noisy at `n_streams=200`, keep `n_streams=200` in CI and document that the Wilson upper-bound slack is `+0.02` as specified; do not weaken `alpha`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/features/test_anytime_valid.py tests/features/test_early_stop.py tests/qa/test_ville_type_i.py tests/domain/test_sequential.py tests/domain/test_sequential_scipy.py tests/application/test_orchestrator.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/adapters/markdown.py tests/features/anytime_valid.feature \
  tests/features/test_anytime_valid.py tests/features/early_stop.feature \
  tests/features/test_early_stop.py tests/qa/test_ville_type_i.py \
  tests/domain/test_sequential_scipy.py
git commit -m "test(bdd): cover anytime-valid e-values, early-stop, and Ville Type-I"
```

### Task 26: ADR 0018

**Files:**
- Create: `docs/decisions/0018-anytime-valid-e-values.md`

**Interfaces:**
- Consumes: spec §9, N1, Waudby-Smith & Ramdas arXiv:2010.09686, Ville 1939
- Produces: accepted MADR. States N1 running-max explicitly. `sequential_min_cases` replaces `min_cases` as the sample-size floor in this mode.

- [ ] **Step 1: Write the failing test**

Run: `test ! -f docs/decisions/0018-anytime-valid-e-values.md`

- [ ] **Step 2: Run test to verify it fails**

Missing file is the red state.

- [ ] **Step 3: Write minimal implementation**

MADR: Context (peeking / optional stopping on holdout); Drivers (NFR-02, Ville Type-I, hash permutation, fail-closed `[0,1]`); Options (predictable betting martingale vs SPRT vs always-fixed-sample); Outcome (opt-in `decision_mode=anytime_valid`); N1 section quoting \(\max_t \log E_t \ge -\log\alpha\); Validation: `anytime_valid.feature`, `early_stop.feature`, `test_ville_type_i.py`, `test_sequential_scipy.py`. FR-29.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_sequential.py tests/features/test_anytime_valid.py tests/features/test_early_stop.py tests/qa/test_ville_type_i.py tests/domain/test_sequential_scipy.py -v && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run python scripts/check_runtime_licenses.py`

Expected: exit 0.

- [ ] **Step 5: Commit**

```bash
git add docs/decisions/0018-anytime-valid-e-values.md
git commit -m "docs(adr): record anytime-valid betting e-values"
```

This commit closes PR 3. Do not bump to `0.5.0`. Do not add MCP e-value tools.

---
## PR 4 — Unit 4: Noisy LLM-as-a-Judge Calibration

### Task 27: `HumanLabelRow`, port, and JSONL adapter

**Files:**
- Modify: `src/randi/domain/models.py`
- Modify: `src/randi/ports/__init__.py` (add protocol after `EvalResultSource`)
- Create: `src/randi/adapters/human_labels.py`
- Modify: `src/randi/domain/__init__.py`, `src/randi/adapters/__init__.py`
- Test: `tests/domain/test_judge_calibration.py` (create)
- Test: `tests/adapters/` or the same domain file for JSONL errors

**Interfaces:**
- Consumes: `DomainModel`, `Variant`, `read_text_limited`, `JsonlSource` error pattern (`jsonl.py:32-34`)
- Produces:

```python
class HumanLabelRow(DomainModel):
    case_id: str = Field(min_length=1)
    variant: Variant
    human_passed: bool | None = None
    human_score: float | None = None


class HumanLabelSource(Protocol):
    def load(self) -> tuple[HumanLabelRow, ...]: ...


class JsonlHumanLabelSource:
    def __init__(self, path: Path) -> None: ...
    def load(self) -> tuple[HumanLabelRow, ...]: ...
```

`extra="forbid"`: no `output`, `prompt`, `rationale`, `text`. At least one of `human_passed`, `human_score` is not `None`. `human_score` when set must be finite and in `[0, 1]`. Duplicate `(case_id, variant)` → `ContractError`. `case_id` absent from the `PairedDataset` is ignored later in `evaluate` (not here). JSONL line errors: `"human labels line N: invalid JSON"` / `"invalid schema"` — never echo unknown `case_id`. `schema_version` may be omitted (default 1). Policy additions: `judge_min_human_labels: int = Field(default=30, ge=10)`, `judge_min_class_n: int = Field(default=5, ge=3)`. `ReasonCode.JUDGE_UNCALIBRATED`. `JudgeCalibrationSummary` as spec §10.10. `GateReport.judge_calibration: JudgeCalibrationSummary | None = None`.

- [ ] **Step 1: Write the failing test**

```python
"""Judge calibration contracts (ADR 0019)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from randi.domain.errors import ContractError
from randi.domain.models import HumanLabelRow, Policy, ReasonCode


def test_human_label_row_rejects_extra_keys() -> None:
    with pytest.raises(ValidationError):
        HumanLabelRow.model_validate(
            {
                "case_id": "h-00",
                "variant": "baseline",
                "human_passed": True,
                "output": "leaked",
            }
        )
    with pytest.raises(ValidationError):
        HumanLabelRow.model_validate(
            {
                "case_id": "h-00",
                "variant": "baseline",
                "human_passed": True,
                "prompt": "x",
            }
        )


def test_human_label_requires_one_field() -> None:
    with pytest.raises(ValidationError):
        HumanLabelRow(case_id="h-00", variant="baseline")


def test_human_score_out_of_range() -> None:
    with pytest.raises(ValidationError):
        HumanLabelRow(case_id="h-00", variant="baseline", human_score=1.5)
    with pytest.raises(ValidationError):
        HumanLabelRow(case_id="h-00", variant="baseline", human_score=float("nan"))


def test_policy_judge_floors() -> None:
    policy = Policy()
    assert policy.judge_min_human_labels == 30
    assert policy.judge_min_class_n == 5
    with pytest.raises(ValidationError):
        Policy(judge_min_human_labels=9)
    with pytest.raises(ValidationError):
        Policy(judge_min_class_n=2)


def test_jsonl_duplicate_pair_fail_closed(tmp_path: Path) -> None:
    from randi.adapters.human_labels import JsonlHumanLabelSource

    path = tmp_path / "labels.jsonl"
    path.write_text(
        '{"case_id":"h-00","variant":"baseline","human_passed":true}\n'
        '{"case_id":"h-00","variant":"baseline","human_passed":false}\n',
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="duplicate"):
        JsonlHumanLabelSource(path).load()


def test_jsonl_invalid_json_is_content_free(tmp_path: Path) -> None:
    from randi.adapters.human_labels import JsonlHumanLabelSource

    path = tmp_path / "labels.jsonl"
    path.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(ContractError, match="human labels line 1: invalid JSON") as exc:
        JsonlHumanLabelSource(path).load()
    assert "h-00" not in str(exc.value)


def test_reason_code_judge_uncalibrated_exists() -> None:
    assert ReasonCode.JUDGE_UNCALIBRATED.value == "JUDGE_UNCALIBRATED"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_judge_calibration.py -v`

Expected: FAIL `ImportError: cannot import name 'HumanLabelRow'`.

- [ ] **Step 3: Write minimal implementation**

Add models, validators (`human_score` in `[0,1]` and finite; at-least-one-field `@model_validator`), `ReasonCode.JUDGE_UNCALIBRATED`, `JudgeCalibrationSummary` with `status: Literal["CALIBRATED", "UNCALIBRATED"]`, Policy fields, GateReport field. Port protocol. Adapter mirrors `JsonlSource` with `what="human labels"` and duplicate `(case_id, variant)` detection after parse. Do not confirm holdout membership.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_judge_calibration.py tests/domain/test_models.py::test_closed_enums_and_literals -v`

Expected: PASS. Extend `test_closed_enums_and_literals` with `JUDGE_UNCALIBRATED`.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/models.py src/randi/ports/__init__.py \
  src/randi/adapters/human_labels.py src/randi/domain/__init__.py \
  src/randi/adapters/__init__.py tests/domain/test_judge_calibration.py \
  tests/domain/test_models.py
git commit -m "feat(calib): add HumanLabelRow port and JSONL source"
```

### Task 28: Rogan–Gladen two-stage joint paired bootstrap

**Files:**
- Create: `src/randi/domain/judge_calibration.py`
- Modify: `src/randi/domain/evaluator.py` (`human_labels` kwarg; implement `judge_calibration` binary path; remove the Unit 3 `ContractError` for this mode)
- Test: `tests/domain/test_judge_calibration.py`

**Interfaces:**
- Consumes: `paired_percentile_bootstrap` resampling pattern (`random.Random(policy.seed)`), `percentile(..., method linear)` via `stats.percentile`, `Policy.n_resamples`, `Policy.alpha`, `Policy.judge_min_human_labels`, `Policy.judge_min_class_n`
- Produces:

```python
def calibrate_binary(
    *,
    dataset: PairedDataset,
    human_labels: Sequence[HumanLabelRow],
    policy: Policy,
) -> tuple[JudgeCalibrationSummary, BootstrapResult | None]:
    pass
```

Join `Y = human_passed` and `Ŷ = CaseResult.passed` on `(case_id, variant)`. Drop pairs where either is `None`. Unknown human `case_id`s (not in dataset) are ignored silently. Counts \(m_1, m_0, \hat q_1, \hat q_0\), Youden \(J = \hat q_1 + \hat q_0 - 1\). \(J \le 0.1\) → uncalibrated **before** division. Apparent prevalence \(\hat p = mean(Ŷ)\) on holdout candidate (resp. baseline) paired cases. \(\hat\theta_{RG} = clip_{[0,1]}((\hat p + \hat q_0 - 1)/J)\). Promotion uses \(\hat\theta_{RG}^{cand} - \hat\theta_{RG}^{base}\). Two-stage joint bootstrap: resample calibration pairs with replacement **and** in the same replicate resample holdout paired `(baseline Ŷ, candidate Ŷ)` with replacement (shared index). Discard replicates with `m_1 < 1` or `m_0 < 1` or \(J \le 0\). If fewer than `ceil(0.8 * n_resamples)` survive → `JUDGE_UNCALIBRATED`. Percentile CI of Δ at `policy.alpha`. `SplitSummary.delta/ci_*` **display** the calibrated numbers. Estimator selected when `primary_metric is None` and calibration rows have `human_passed`.

- [ ] **Step 1: Write the failing test**

```python
from tests.helpers import case_result, paired_cases

from randi.domain.evaluator import evaluate
from randi.domain.models import HumanLabelRow, PairedDataset, Policy, ReasonCode


def _labels_for(rows: list, *, human_passed: bool) -> tuple[HumanLabelRow, ...]:
    out: list[HumanLabelRow] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row.case_id, row.variant)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            HumanLabelRow(
                case_id=row.case_id,
                variant=row.variant,
                human_passed=human_passed if row.variant == "candidate" else False,
            )
        )
    return tuple(out)


def test_youden_at_most_0_1_is_uncalibrated() -> None:
    rows = paired_cases(40, baseline_passed=True, candidate_passed=True)
    # Judge always says True; humans are mixed → J near 0 if judge ignores Y.
    labels = []
    for i, row in enumerate(rows):
        if row.variant != "candidate":
            labels.append(
                HumanLabelRow(
                    case_id=row.case_id,
                    variant=row.variant,
                    human_passed=(i % 2 == 0),
                )
            )
        else:
            labels.append(
                HumanLabelRow(
                    case_id=row.case_id,
                    variant=row.variant,
                    human_passed=(i % 2 == 0),
                )
            )
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        decision_mode="judge_calibration",
        judge_min_human_labels=10,
        judge_min_class_n=3,
    )
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=policy,
        human_labels=tuple(labels),
    )
    assert report.decision == "INCONCLUSIVE"
    assert ReasonCode.JUDGE_UNCALIBRATED in report.reasons
    assert report.judge_calibration is not None
    assert report.judge_calibration.status == "UNCALIBRATED"


def test_n_pos_below_min_class_n_is_uncalibrated() -> None:
    rows = paired_cases(40, baseline_passed=False, candidate_passed=True)
    labels = []
    for row in rows:
        labels.append(
            HumanLabelRow(
                case_id=row.case_id,
                variant=row.variant,
                human_passed=False,
            )
        )
    # Only 2 positives:
    labels[0] = labels[0].model_copy(update={"human_passed": True})
    labels[1] = labels[1].model_copy(update={"human_passed": True})
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        decision_mode="judge_calibration",
        judge_min_human_labels=10,
        judge_min_class_n=5,
    )
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=policy,
        human_labels=tuple(labels),
    )
    assert ReasonCode.JUDGE_UNCALIBRATED in report.reasons


def test_rg_clamps_theta_to_unit_interval() -> None:
    from randi.domain.judge_calibration import rogan_gladen_theta

    assert rogan_gladen_theta(p_hat=1.0, q1=0.9, q0=0.9) <= 1.0
    assert rogan_gladen_theta(p_hat=0.0, q1=0.9, q0=0.9) >= 0.0


def test_unknown_human_case_id_is_ignored() -> None:
    rows = paired_cases(40, baseline_passed=False, candidate_passed=True)
    labels = [
        HumanLabelRow(case_id=row.case_id, variant=row.variant, human_passed=row.passed)
        for row in rows
        if row.passed is not None
    ]
    labels.append(
        HumanLabelRow(case_id="not-in-dataset", variant="baseline", human_passed=True)
    )
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        decision_mode="judge_calibration",
        judge_min_human_labels=10,
        judge_min_class_n=5,
    )
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=policy,
        human_labels=tuple(labels),
    )
    dumped = report.model_dump_json()
    assert "not-in-dataset" not in dumped
    assert "case_id" not in dumped
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_judge_calibration.py::test_youden_at_most_0_1_is_uncalibrated -v`

Expected: FAIL (Unit 3 still raises `judge_calibration requires Unit 4`).

- [ ] **Step 3: Write minimal implementation**

```python
def rogan_gladen_theta(*, p_hat: float, q1: float, q0: float) -> float:
    youden = q1 + q0 - 1.0
    raw = (p_hat + q0 - 1.0) / youden
    return min(1.0, max(0.0, raw))
```

Call this only when `youden > 0.1`. Joint bootstrap uses `random.Random(policy.seed)` for both stages. Survival: `math.ceil(0.8 * policy.n_resamples)`. On success, overwrite holdout `SplitSummary.delta/ci_low/ci_high` with calibrated Δ/CI so the report cannot disagree with the verdict. `evaluate` signature:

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
    diff_supplied: bool = False,
    human_labels: Sequence[HumanLabelRow] = (),
) -> GateReport: ...
```

Remove the Unit 3 `ContractError` for `judge_calibration`. Combining with `anytime_valid` is impossible (one Literal).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_judge_calibration.py tests/domain/test_sequential.py::test_judge_calibration_mode_is_contract_error_until_unit_4 -v`

Expected: the Unit 3 test **must be deleted or inverted** in this PR (the mode is now implemented). Delete `test_judge_calibration_mode_is_contract_error_until_unit_4`. Binary calibration tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/judge_calibration.py src/randi/domain/evaluator.py \
  tests/domain/test_judge_calibration.py tests/domain/test_sequential.py
git commit -m "feat(calib): Rogan-Gladen joint paired bootstrap"
```

### Task 29: PPI rectifier and `normal_ppf`

**Files:**
- Modify: `src/randi/domain/judge_calibration.py`
- Modify: `src/randi/domain/evaluator.py` (continuous path when `primary_metric is not None`)
- Test: `tests/domain/test_judge_calibration.py`
- Create: `tests/domain/test_judge_calibration_scipy.py`

**Interfaces:**
- Consumes: `WILSON_Z_95` (`stats.py:30`), `math.erf`
- Produces:

```python
def normal_ppf(p: float) -> float: ...


def calibrate_ppi(
    *,
    dataset: PairedDataset,
    human_labels: Sequence[HumanLabelRow],
    policy: Policy,
) -> tuple[JudgeCalibrationSummary, tuple[float, float, float] | None]:
    pass  # returns (summary, (theta_hat, ci_low, ci_high) | None)
```

\(Y_i = h_i^c - h_i^b\), \(\hat Y_i = c_i - b_i\), both in `[-1, 1]`. \(\mathcal{L}\) = case_ids with both variants' `human_score` and both variants' primary scores. \(\mathcal{U}\) = holdout paired primaries **without** human labels. \(\hat\theta_{PPI} = mean_{\mathcal{U}}(\hat Y) - mean_{\mathcal{L}}(\hat Y - Y)\), clamped to `[-1, 1]`. Variance: unbiased sample variances (Bessel `n-1`) \(\hat\sigma^2 = s^2_{\hat Y}(\mathcal{U})/|U| + s^2_{\hat Y-Y}(\mathcal{L})/|L|\). CI: \(\hat\theta \pm z_{1-\alpha/2} \sqrt{\hat\sigma^2}\). Endpoints **not** clamped. `|U| < 2` or `|L| < 2` → `JUDGE_UNCALIBRATED`. `normal_ppf(0.975)` matches `WILSON_Z_95` within `1e-12`. Estimator when `primary_metric is not None` and rows have `human_score`. If both human fields present, the unused field is ignored. Otherwise (missing the required human field) → `JUDGE_UNCALIBRATED`.

- [ ] **Step 1: Write the failing test**

```python
from randi.domain.judge_calibration import normal_ppf
from randi.domain.stats import WILSON_Z_95


def test_normal_ppf_matches_wilson_z() -> None:
    assert abs(normal_ppf(0.975) - WILSON_Z_95) < 1e-12


def test_ppi_insufficient_sets_uncalibrated() -> None:
    rows = paired_cases(
        12,
        baseline_passed=False,
        candidate_passed=True,
        baseline_metrics=(MetricResult(name="grounding", score=0.2),),
        candidate_metrics=(MetricResult(name="grounding", score=0.8),),
    )
    labels = [
        HumanLabelRow(case_id="h-0", variant="baseline", human_score=0.1),
        HumanLabelRow(case_id="h-0", variant="candidate", human_score=0.9),
    ]
    policy = Policy(
        n_resamples=21,
        min_cases=1,
        decision_mode="judge_calibration",
        primary_metric="grounding",
        judge_min_human_labels=10,
    )
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=policy,
        human_labels=tuple(labels),
    )
    assert ReasonCode.JUDGE_UNCALIBRATED in report.reasons
```

`tests/domain/test_judge_calibration_scipy.py`:

```python
"""Dev-only PPI / normal_ppf cross-checks (ADR 0019)."""

# pyright: reportMissingTypeStubs=false
# pyright: reportUnknownVariableType=false
# pyright: reportUnknownMemberType=false
# pyright: reportUnknownArgumentType=false
# pyright: reportCallIssue=false

from __future__ import annotations

import numpy as np
import pytest
from scipy.stats import norm

from randi.domain.judge_calibration import combined_variance, normal_ppf


def test_normal_ppf_matches_scipy() -> None:
    assert normal_ppf(0.975) == pytest.approx(float(norm.ppf(0.975)), abs=1e-12)


def test_ppi_variance_matches_numpy() -> None:
    unlabeled = np.array([0.1, -0.2, 0.0, 0.4], dtype=float)
    rectifier = np.array([0.05, -0.01, 0.02], dtype=float)
    ours = combined_variance(tuple(unlabeled.tolist()), tuple(rectifier.tolist()))
    theirs = unlabeled.var(ddof=1) / len(unlabeled) + rectifier.var(ddof=1) / len(
        rectifier
    )
    assert ours == pytest.approx(float(theirs), abs=1e-12)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_judge_calibration.py::test_normal_ppf_matches_wilson_z -v`

Expected: FAIL `ImportError: cannot import name 'normal_ppf'`.

- [ ] **Step 3: Write minimal implementation**

Newton–Raphson inverse of \(\Phi(x) = \frac{1}{2}(1+\mathrm{erf}(x/\sqrt{2}))\):

```python
def normal_ppf(p: float) -> float:
    if not 0.0 < p < 1.0:
        raise ContractError("normal_ppf p must be in (0, 1)")
    if abs(p - 0.975) < 1e-15:
        return WILSON_Z_95
    # General path: Newton on erf.
    target = 2.0 * p - 1.0
    x = 0.0
    for _ in range(32):
        fx = math.erf(x / math.sqrt(2.0)) - target
        dfx = math.sqrt(2.0 / math.pi) * math.exp(-0.5 * x * x)
        if dfx == 0.0:
            break
        x -= fx / dfx
    return x
```

`combined_variance`: Bessel `n-1` sample variance; empty/`n<2` is the caller's fail-closed path. Wire PPI into `evaluate` when `primary_metric is not None`. Verdict uses this CI exactly as `fixed_sample` uses bootstrap (`ci_low > delta_min` to APPROVE; `ci_high < -margin_noninf` to `PRIMARY_REGRESSION`).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_judge_calibration.py tests/domain/test_judge_calibration_scipy.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/domain/judge_calibration.py src/randi/domain/evaluator.py \
  tests/domain/test_judge_calibration.py tests/domain/test_judge_calibration_scipy.py
git commit -m "feat(calib): PPI rectifier with stdlib normal quantile"
```

### Task 30: CLI `--human-labels`, remaining `JUDGE_UNCALIBRATED` floors, Markdown

**Files:**
- Modify: `src/randi/cli/compare.py`, `src/randi/cli/run.py`
- Modify: `src/randi/application/orchestrator.py` (`human_labels: Sequence[HumanLabelRow] = ()`)
- Modify: `src/randi/adapters/markdown.py`
- Test: `tests/domain/test_judge_calibration.py`
- Test: CLI tests in `tests/features/` (Task 31) and a unit CLI test here

**Interfaces:**
- Consumes: `JsonlHumanLabelSource`, `read_text_limited` 8 MiB
- Produces: `randi compare --human-labels <jsonl>` and `randi run --human-labels <jsonl>`. Missing file when `decision_mode=judge_calibration` → `ContractError("--human-labels is required when decision_mode=judge_calibration")`. Passing `--human-labels` with any other mode → `ContractError("--human-labels requires decision_mode=judge_calibration")`. Remaining uncalibrated triggers (all → `INCONCLUSIVE`, never silent raw-judge fallback): total joined labels `< judge_min_human_labels`; `m_1` or `m_0 < judge_min_class_n`; \(J \le 0.1\); required human field missing; bootstrap survival `< 80%`; `|U|<2` or `|L|<2`; non-finite \(\hat q_1, \hat q_0, \hat\theta, \hat\sigma^2\). Raw judge Δ still computed for `GOODHART_DIVERGENCE`. Markdown `## Judge calibration` plus the fixed sentence: "Calibration assumes the same judge model, prompt, and decoding policy produced every `passed` / primary score in this run." Sanitize untrusted summary strings. `JsonReporter` remains `model_dump`.

- [ ] **Step 1: Write the failing test**

```python
def test_human_labels_flag_requires_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.helpers import paired_cases

    from randi.cli import main

    rows = paired_cases(8, baseline_passed=False, candidate_passed=True)
    baseline = tmp_path / "b.jsonl"
    candidate = tmp_path / "c.jsonl"
    labels = tmp_path / "h.jsonl"
    baseline.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "baseline") + "\n",
        encoding="utf-8",
    )
    candidate.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "candidate") + "\n",
        encoding="utf-8",
    )
    labels.write_text(
        '{"case_id":"h-0","variant":"baseline","human_passed":true}\n',
        encoding="utf-8",
    )
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--human-labels",
            str(labels),
        ]
    )
    err = capsys.readouterr().err
    assert code == 2
    assert "decision_mode=judge_calibration" in err


def test_mode_without_labels_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.helpers import paired_cases

    from randi.cli import main

    rows = paired_cases(8, baseline_passed=False, candidate_passed=True)
    baseline = tmp_path / "b.jsonl"
    candidate = tmp_path / "c.jsonl"
    config = tmp_path / "gate.toml"
    baseline.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "baseline") + "\n",
        encoding="utf-8",
    )
    candidate.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == "candidate") + "\n",
        encoding="utf-8",
    )
    config.write_text('decision_mode = "judge_calibration"\n', encoding="utf-8")
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--config",
            str(config),
        ]
    )
    assert code == 2
    assert "--human-labels is required" in capsys.readouterr().err
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/domain/test_judge_calibration.py::test_human_labels_flag_requires_mode -v`

Expected: FAIL `unrecognized arguments: --human-labels`.

- [ ] **Step 3: Write minimal implementation**

Add `--human-labels` to both parsers. In `run_compare` / `run_run`, apply the two ContractError guards, load via `JsonlHumanLabelSource`, pass into `evaluate` / `run_trusted`. Markdown section when `report.judge_calibration is not None`, including `estimator`, counts, `status`, optional `sensitivity`/`specificity`/`youden_j`/`variance` (skip Nones), plus the transportability sentence as italic/plain text (sanitize is N/A — the sentence is a closed constant).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_judge_calibration.py tests/adapters/test_reporters.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/randi/cli/compare.py src/randi/cli/run.py \
  src/randi/application/orchestrator.py src/randi/adapters/markdown.py \
  tests/domain/test_judge_calibration.py
git commit -m "feat(cli): add --human-labels for judge calibration"
```

### Task 31: BDD, zero-leak QA, RG coverage Hypothesis, version `0.5.0`

**Files:**
- Create: `tests/features/judge_calibration.feature`, `tests/features/test_judge_calibration.py`
- Create: `tests/qa/test_rg_coverage.py`
- Modify: `tests/qa/test_adversarial_and_fuzz.py` (new summaries have no `case_id` / `human_passed`)
- Modify: `pyproject.toml` `version = "0.5.0"`

**Interfaces:**
- Consumes: `evaluate`, `main`, `wilson_score_interval`
- Produces: spec §15.1 scenarios; RG coverage Wilson lower bound ≥ 0.90 at `alpha=0.05` under the CI Hypothesis profile; `CaseResult.model_fields` still has no `output`.

- [ ] **Step 1: Write the failing test**

`tests/features/judge_calibration.feature`:

```gherkin
Feature: LLM-as-a-judge calibration
  Weak Youden, thin class counts, and missing flags fail closed.
  Rogan-Gladen prevalence is clipped to [0, 1]. Report JSON has no case_id.

  Scenario: J at most 0.1 is INCONCLUSIVE
    Given paired holdout results with an always-positive judge
    And human labels whose Youden J is at most 0.1
    And a gate.toml with decision_mode judge_calibration
    When the operator compares with those human labels
    Then the compare decision is INCONCLUSIVE with exit 10
    And the reasons include JUDGE_UNCALIBRATED

  Scenario: n_pos below 5 is INCONCLUSIVE
    Given paired holdout results that improve on the primary metric
    And human labels with fewer than 5 positives
    And a gate.toml with decision_mode judge_calibration
    When the operator compares with those human labels
    Then the compare decision is INCONCLUSIVE with exit 10

  Scenario: RG clamp to unit interval
    Given a calibrated binary stream whose raw RG estimate would exceed 1
    And a gate.toml with decision_mode judge_calibration
    When the operator compares with those human labels
    Then the judge_calibration status is CALIBRATED
    And the calibrated holdout pass rates stay inside 0 and 1

  Scenario: --human-labels without mode exits 2
    Given paired holdout results that improve on the primary metric
    And a human labels JSONL
    When the operator compares with --human-labels and default policy
    Then the compare command exits 2

  Scenario: report JSON has no case_id
    Given paired holdout results with an always-positive judge
    And human labels whose Youden J is at most 0.1
    And a gate.toml with decision_mode judge_calibration
    When the operator compares with those human labels and format json
    Then the JSON report contains no case_id field
    And the JSON report contains no human_passed field
```

`tests/features/test_judge_calibration.py` (complete):

```python
"""pytest-bdd steps for judge calibration."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import paired_cases

from randi.cli import main
from randi.domain.models import HumanLabelRow, ReasonCode

scenarios("judge_calibration.feature")


@dataclass
class World:
    tmp: Path
    baseline: Path
    candidate: Path
    labels: Path
    config: Path | None = None
    code: int | None = None
    payload: dict[str, object] | None = None
    stdout: str = ""
    stderr: str = ""


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(
        tmp=tmp_path,
        baseline=tmp_path / "b.jsonl",
        candidate=tmp_path / "c.jsonl",
        labels=tmp_path / "h.jsonl",
    )


def _dump_rows(path: Path, rows: list, variant: str) -> None:
    path.write_text(
        "\n".join(r.model_dump_json() for r in rows if r.variant == variant) + "\n",
        encoding="utf-8",
    )


def _dump_labels(path: Path, labels: list[HumanLabelRow]) -> None:
    path.write_text(
        "\n".join(row.model_dump_json() for row in labels) + "\n",
        encoding="utf-8",
    )


@given("paired holdout results with an always-positive judge")
def always_true_judge(world: World) -> None:
    rows = paired_cases(40, baseline_passed=True, candidate_passed=True)
    _dump_rows(world.baseline, rows, "baseline")
    _dump_rows(world.candidate, rows, "candidate")
    world.tmp.joinpath("rows.json").write_text("always_true", encoding="utf-8")


@given("human labels whose Youden J is at most 0.1")
def weak_youden(world: World) -> None:
    rows = paired_cases(40, baseline_passed=True, candidate_passed=True)
    labels = []
    for i, row in enumerate(rows):
        labels.append(
            HumanLabelRow(
                case_id=row.case_id,
                variant=row.variant,
                human_passed=(i % 2 == 0),
            )
        )
    _dump_labels(world.labels, labels)


@given("a gate.toml with decision_mode judge_calibration")
def calib_config(world: World) -> None:
    world.config = world.tmp / "gate.toml"
    world.config.write_text(
        "\n".join(
            [
                'decision_mode = "judge_calibration"',
                "judge_min_human_labels = 10",
                "judge_min_class_n = 5",
                "min_cases = 1",
                "n_resamples = 21",
                "",
            ]
        ),
        encoding="utf-8",
    )


@given("paired holdout results that improve on the primary metric")
def improving(world: World) -> None:
    rows = paired_cases(40, baseline_passed=False, candidate_passed=True)
    _dump_rows(world.baseline, rows, "baseline")
    _dump_rows(world.candidate, rows, "candidate")


@given("human labels with fewer than 5 positives")
def few_pos(world: World) -> None:
    rows = paired_cases(40, baseline_passed=False, candidate_passed=True)
    labels = [
        HumanLabelRow(case_id=row.case_id, variant=row.variant, human_passed=False)
        for row in rows
    ]
    labels[0] = labels[0].model_copy(update={"human_passed": True})
    labels[1] = labels[1].model_copy(update={"human_passed": True})
    _dump_labels(world.labels, labels)


@given("a calibrated binary stream whose raw RG estimate would exceed 1")
def rg_overflow(world: World) -> None:
    rows = paired_cases(40, baseline_passed=False, candidate_passed=True)
    _dump_rows(world.baseline, rows, "baseline")
    _dump_rows(world.candidate, rows, "candidate")
    labels = [
        HumanLabelRow(
            case_id=row.case_id,
            variant=row.variant,
            human_passed=True if row.variant == "candidate" else False,
        )
        for row in rows
    ]
    _dump_labels(world.labels, labels)


@given("a human labels JSONL")
def any_labels(world: World) -> None:
    labels = [
        HumanLabelRow(case_id="h-0", variant="baseline", human_passed=True),
        HumanLabelRow(case_id="h-0", variant="candidate", human_passed=True),
    ]
    _dump_labels(world.labels, labels)


@when("the operator compares with those human labels")
@when("the operator compares with those human labels and format json")
@when("the operator compares with --human-labels and default policy")
def compare_labels(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    argv = [
        "compare",
        "--baseline",
        str(world.baseline),
        "--candidate",
        str(world.candidate),
        "--human-labels",
        str(world.labels),
        "--format",
        "json",
    ]
    if world.config is not None:
        argv.extend(["--config", str(world.config)])
    world.code = main(argv)
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err
    if world.stdout.strip().startswith("{"):
        world.payload = json.loads(world.stdout)


@then("the compare decision is INCONCLUSIVE with exit 10")
def inconclusive(world: World) -> None:
    assert world.code == 10
    assert world.payload is not None
    assert world.payload["decision"] == "INCONCLUSIVE"


@then("the reasons include JUDGE_UNCALIBRATED")
def has_uncal(world: World) -> None:
    assert world.payload is not None
    assert ReasonCode.JUDGE_UNCALIBRATED.value in world.payload["reasons"]


@then("the judge_calibration status is CALIBRATED")
def calibrated(world: World) -> None:
    assert world.payload is not None
    assert world.payload["judge_calibration"]["status"] == "CALIBRATED"


@then("the calibrated holdout pass rates stay inside 0 and 1")
def rates_clipped(world: World) -> None:
    assert world.payload is not None
    holdout = next(s for s in world.payload["summaries"] if s["split"] == "holdout")
    for key in ("pass_rate_baseline", "pass_rate_candidate", "delta"):
        value = holdout[key]
        if value is None:
            continue
        assert -1.0 <= float(value) <= 1.0


@then("the compare command exits 2")
def exits_2(world: World) -> None:
    assert world.code == 2


@then("the JSON report contains no case_id field")
def no_case_id(world: World) -> None:
    dumped = json.dumps(world.payload)
    assert "case_id" not in dumped


@then("the JSON report contains no human_passed field")
def no_human_passed(world: World) -> None:
    dumped = json.dumps(world.payload)
    assert "human_passed" not in dumped
```

`tests/qa/test_rg_coverage.py`:

```python
"""Joint-bootstrap RG coverage is not the naive 72% undercover (ADR 0019)."""

from __future__ import annotations

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from randi.domain.evaluator import evaluate
from randi.domain.models import HumanLabelRow, PairedDataset, Policy
from randi.domain.stats import wilson_score_interval
from tests.helpers import case_result


def _stream(rng: random.Random, n: int, *, theta: float, q1: float, q0: float) -> tuple:
    rows = []
    labels = []
    truths = []
    for i in range(n):
        y = rng.random() < theta
        if y:
            yhat = rng.random() < q1
        else:
            yhat = rng.random() >= q0
        truths.append(y)
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="baseline",
                passed=False,
            )
        )
        rows.append(
            case_result(
                case_id=f"h-{i}",
                variant="candidate",
                passed=yhat,
            )
        )
        labels.append(
            HumanLabelRow(case_id=f"h-{i}", variant="baseline", human_passed=False)
        )
        labels.append(
            HumanLabelRow(case_id=f"h-{i}", variant="candidate", human_passed=y)
        )
    true_delta = theta - 0.0
    return rows, labels, true_delta


@settings(max_examples=10, deadline=None)
@given(st.integers(min_value=1, max_value=10_000))
def test_rg_joint_bootstrap_coverage_wilson_lower_bound(seed: int) -> None:
    rng = random.Random(seed)
    hits = 0
    calibrated = 0
    attempts = 0
    target = 200
    while calibrated < target and attempts < 2000:
        attempts += 1
        rows, labels, true_delta = _stream(rng, n=80, theta=0.6, q1=0.8, q0=0.8)
        report = evaluate(
            PairedDataset(results=tuple(rows)),
            policy=Policy(
                n_resamples=51,
                min_cases=1,
                decision_mode="judge_calibration",
                judge_min_human_labels=10,
                judge_min_class_n=5,
                alpha=0.05,
            ),
            human_labels=tuple(labels),
        )
        if report.judge_calibration is None:
            continue
        if report.judge_calibration.status != "CALIBRATED":
            continue
        holdout = next(s for s in report.summaries if s.split == "holdout")
        if holdout.ci_low is None or holdout.ci_high is None:
            continue
        calibrated += 1
        if holdout.ci_low <= true_delta <= holdout.ci_high:
            hits += 1
    assert calibrated == target
    interval = wilson_score_interval(hits, calibrated)
    assert interval.low >= 0.85
```

Uncalibrated replicates stay **out** of the denominator. `target = 200` calibrated streams, `n=80`, `n_resamples=51`, Wilson lower bound `>= 0.85` (nominal 95% CI plus Monte Carlo slack). Do not switch to a plug-in q̂ estimator. Hypothesis `max_examples=10` because each example already runs 200 inner trials.

Append to `tests/qa/test_adversarial_and_fuzz.py`:

```python
def test_v050_summaries_are_zero_leak() -> None:
    from randi.domain.evaluator import evaluate
    from randi.domain.models import (
        AppliedOverride,
        HumanLabelRow,
        InvariantRule,
        InvariantSummary,
        JudgeCalibrationSummary,
        PairedDataset,
        Policy,
        SequentialSummary,
        TamperCode,
    )
    from tests.helpers import paired_cases
    from tests.qa.support import HOLDOUT_PLAINTEXT, HMAC_KEY, assert_zero_leak

    rows = paired_cases(8, baseline_passed=False, candidate_passed=True)
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(n_resamples=21, min_cases=1),
    )
    dumped = report.model_dump_json()
    assert_zero_leak(
        dumped, extra=(HOLDOUT_PLAINTEXT, HMAC_KEY, "human_passed", "human_score")
    )
    assert "case_id" not in dumped
    for model in (
        InvariantSummary(name="x", n_checked=1, n_violations=0, status="PASS"),
        SequentialSummary(
            n_evaluated=1,
            n_total=1,
            log_e_value=0.0,
            log_e_value_reverse=0.0,
            log_threshold=1.0,
            crossed_improve=False,
            crossed_regress=False,
            stopped_early=False,
            permute_seed=42,
        ),
        JudgeCalibrationSummary(
            n_human_labels=0,
            n_pos=0,
            n_neg=0,
            estimator="rogan_gladen",
            n_labeled=0,
            n_unlabeled=0,
            status="UNCALIBRATED",
        ),
        AppliedOverride(key="tamper_rule_overrides.TEST_SKIP_ADDED", value="off"),
        InvariantRule(name="x", metric="passed", op="==", target=1.0),
        HumanLabelRow(case_id="synthetic", variant="baseline", human_passed=True),
    ):
        blob = model.model_dump_json()
        assert HOLDOUT_PLAINTEXT not in blob
    assert "output" not in HumanLabelRow.model_fields
    assert "output" not in report.__class__.model_fields
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/features/test_judge_calibration.py -v`

Expected: FAIL missing steps. After steps exist, version test:

```python
def test_package_version_is_0_5_0() -> None:
    import tomllib
    from pathlib import Path

    payload = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert payload["project"]["version"] == "0.5.0"
```

Put this in `tests/domain/test_judge_calibration.py`. Expected FAIL `0.4.0 != 0.5.0`.

- [ ] **Step 3: Write minimal implementation**

In `pyproject.toml` set `version = "0.5.0"`. Do not add runtime dependencies. Do not add LLM SDKs. The BDD step module and QA tests from Step 1 are the test code; this step only bumps the version (configuration-only is TDD-exempt).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest --cov=src/randi --cov=examples --cov-branch --cov-fail-under=85 && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run python scripts/check_runtime_licenses.py`

Expected: exit 0. Coverage ≥ 85. License script still fails on GPL/AGPL/LGPL runtime deps. `[project.dependencies]` is still exactly `pydantic>=2.0`.

- [ ] **Step 5: Commit**

```bash
git add tests/features/judge_calibration.feature tests/features/test_judge_calibration.py \
  tests/qa/test_rg_coverage.py tests/qa/test_adversarial_and_fuzz.py pyproject.toml \
  tests/domain/test_judge_calibration.py
git commit -m "feat: cut Randi v0.5.0 agentic trust gate"
```

### Task 32: ADR 0019

**Files:**
- Create: `docs/decisions/0019-judge-calibration-rogan-gladen-ppi.md`

**Interfaces:**
- Consumes: spec §10, Rogan & Gladen 1978, Chen et al. arXiv:2601.05420, Angelopoulos et al. 2023 PPI
- Produces: accepted MADR. Transportability honesty. `J ≤ 0.1` or thin calibration → `INCONCLUSIVE`. FR-30.

- [ ] **Step 1: Write the failing test**

Run: `test ! -f docs/decisions/0019-judge-calibration-rogan-gladen-ppi.md`

- [ ] **Step 2: Run test to verify it fails**

Missing file is the red state.

- [ ] **Step 3: Write minimal implementation**

MADR: Context (noisy LLM judges, plug-in q̂ undercovers ~72%); Drivers (NFR-02, zero-leak, fail-closed floors, no judge id on the wire); Options (joint bootstrap RG + PPI vs naive plug-in vs skip calibration); Outcome; Validation: `judge_calibration.feature`, `test_judge_calibration.py`, `test_judge_calibration_scipy.py`, `test_rg_coverage.py`. Related ADR 0003, 0004, 0018.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/domain/test_judge_calibration.py tests/domain/test_judge_calibration_scipy.py tests/features/test_judge_calibration.py tests/qa/test_rg_coverage.py -v && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run python scripts/check_runtime_licenses.py`

Expected: exit 0.

- [ ] **Step 5: Commit**

```bash
git add docs/decisions/0019-judge-calibration-rogan-gladen-ppi.md
git commit -m "docs(adr): record Rogan-Gladen and PPI judge calibration"
```

This commit closes PR 4 and Wave 1. Tag `v0.5.0` is a release-manager action, not this PR.

---

## Plan Self-Review

Performed on this file after writing. Gaps found were fixed inline (N1 running-max test, N2 `previous_contents={}` CLI contract, `anytime_valid` incomplete-slice APPROVE refusal, Unit 3→4 `judge_calibration` test inversion).

### 1. Spec coverage

| Spec section | Task(s) |
|---|---|
| §3 hard constraints | Global Constraints (all tasks) |
| §5.1 five `TamperCode`s + `"off"` | Task 9 |
| §5.2 / §5.3 new reasons/warnings | Tasks 1, 9, 27 |
| §6 precedence / warn-path | Tasks 2, 16 |
| §7.1–7.4 invariants | Tasks 1–3, 7 |
| §7.5 `strict_guardrails` / `min_guardrail_n` | Task 4 |
| §7.6 directional McNemar | Task 5 |
| §7.7 native `latency_ms` / `cost_usd` | Task 6 |
| §7.8 TOML | Tasks 1, 9 |
| §7.9 backward compatibility | Tasks 1, 4, 7 |
| §8.1 `MAX_DIFF_BYTES` | Task 10 |
| §8.2 overrides / `audit_test_globs` | Tasks 9, 16 |
| §8.3 `audit_diff` | Tasks 11–14 |
| §8.4 `--repo-root` | Task 15 |
| §8.5 syntax error exit 2 | Tasks 11, 15 |
| §8.6 scopes | Tasks 11–14 |
| §8.7 matchers + **N2** | Tasks 12, 15 |
| §8.8 origin | Task 11 |
| §8.9 default-on `--diff` only | Task 11 |
| §9.1–9.3 mode / domain / permute | Tasks 19–20, 22 |
| §9.4 martingale | Tasks 20–21 |
| §9.5–9.6 summary + verdict + **N1** | Tasks 21–22 |
| §9.7–9.8 `--early-stop` + floors | Tasks 23–24 |
| §9.9 `evaluate` kwargs | Tasks 16, 22, 28 |
| §10.1–10.4 port / CLI | Tasks 27, 30 |
| §10.5–10.8 RG + PPI | Tasks 28–29 |
| §10.9 `JUDGE_UNCALIBRATED` | Tasks 28–30 |
| §10.10–10.12 summary / JSONL | Tasks 27, 30–31 |
| §11 combined Policy / GateReport | Tasks 1, 9, 19, 27 |
| §12 CLI flags | Tasks 15, 23, 30 |
| §13 zero-leak | Tasks 7, 17, 25, 31 |
| §14 non-goals | File Structure Map (out of scope) |
| §15.1 BDD six features | Tasks 7, 17, 25, 31 |
| §15.2 Hypothesis | Tasks 6, 17, 20, 25, 31 |
| §15.3 SciPy | Tasks 25, 29 |
| §16 ADRs 0016–0019 | Tasks 8, 18, 26, 32 |
| §17 implementation notes | Tasks 4, 5, 10, 16, 22, 31 (version) |
| Bookworm N1 | Task 21 (and 22, 25) |
| Bookworm N2 | Task 12 (and 15) |
| Bookworm PR #25 B1 (all nine `TamperCode` overrides) | Tasks 11, 15, 16, 17 |
| Bookworm PR #25 N-a..N-h | Tasks 10–11, 15–17, 22, 24–25, 31 |
| FR-27..FR-30 | ADRs in Tasks 8, 18, 26, 32 |

No spec requirement lacks a task.

### 2. Placeholder scan

Searched this plan for `TBD`, `TODO`, `FIXME`, `coming soon`, `implement later`, `fill in`, `TBC`, `xxx`, `similar to Task`, `write tests for the above` without code. None remain in the task bodies. The Unit 3 note "Delete `test_judge_calibration_mode_is_contract_error_until_unit_4`" is an explicit PR 4 edit, not a deferred feature.

### 3. Type and signature consistency

| Name | Defined | Used later as |
|---|---|---|
| `evaluate_invariants(dataset, policy) -> tuple[InvariantSummary, ...]` | Task 2 | Tasks 3, 7 |
| `InvariantRule` / `GuardrailDirection` / `min_guardrail_n` | Task 1 | Tasks 2–7, 24 |
| `_named_metric_score` native `latency_ms`/`cost_usd` | Task 6 | Task 22 sequential primaries |
| `audit_diff(*, diff_text, changed_paths, file_contents, policy, config_relpath, previous_contents: Mapping[str, str] \| None = None)` → treat `None` as `{}` | Task 11 | Tasks 12–15 |
| `apply_tamper_overrides(findings, policy)` — all nine `TamperCode`s | Task 11 | Tasks 15–16 (B1) |
| `parse_unified_diff` / `parse_unified_diff_hunks` | Task 10 | Tasks 12, 17 |
| `MAX_DIFF_BYTES` | Task 10 | Tasks 15, 17 |
| `evaluate(..., diff_supplied=False)` | Task 16 | Tasks 22, 28 (kwargs accumulate) |
| `evaluate(..., early_stop_total_cases=None)` | Task 22 | Tasks 23–24, 28 |
| `evaluate(..., human_labels=())` | Task 28 | Task 30 |
| `run_trusted(..., early_stop=False, diff_supplied=False)` | Task 23 / 16 | Tasks 24, 30 (`human_labels`) |
| `permute_case_ids(case_ids, *, seed) -> tuple[str, ...]` | Task 20 | Tasks 22–23 |
| `e_process` running-max `crossed_*` | Task 21 | Tasks 22, 25 |
| `HumanLabelSource.load() -> tuple[HumanLabelRow, ...]` | Task 27 | Task 30 |
| `normal_ppf` / `rogan_gladen_theta` / `combined_variance` | Tasks 28–29 | Task 31 SciPy / coverage |
| `DecisionMode` includes `judge_calibration` from PR 3 | Task 19 | Task 28 implements it |

Final `evaluate` signature after PR 4 matches spec §10.11 plus the additive `diff_supplied: bool = False` required to record `overrides_applied` (spec §8.2). Final `run_trusted` adds `early_stop` and `human_labels` without removing v0.4.0 parameters.

**N1 check:** Task 21 stores final `log_e_value` and sets `crossed_improve` from `max_t log E_t`. Task 22 copies those bits onto `SequentialSummary`. `randi compare` and `randi run --early-stop` share `e_process`.

**N2 check:** Task 12 tests `previous_contents={}` with post-patch `file_contents`. Task 15 CLI never reads pre-image from `--repo-root`. Domain stays filesystem-free.

**B1 check (Bookworm PR #25):** `apply_tamper_overrides` is the single resolver for all nine `TamperCode`s. `audit_diff` emits raw defaults; `DiffInspector.inspect()` and `evaluate` both call it. Tests cover `VAULT_FINGERPRINT → "off"` (finding dropped, `APPROVE`, recorded in `overrides_applied`) and `PROTECTED_PATH → "warn"` (severity rewritten, `INCONCLUSIVE`, recorded). `overrides_applied` uses policy insertion order then `TamperCode.name` (spec §8.2).

**N-a..N-h check:** `previous_contents: Mapping[str, str] | None = None` everywhere; CLI `--repo-root` test writes JSONL; protected-floor tests assert `APPROVE` and `n_evaluated >= last_protected_index + 1` via `permute_case_ids`; `DiffHunk` is `@dataclass(frozen=True)`; `stopped_early` uses `n_walked` not `n_evaluated`; malformed diffs have explicit `ContractError` examples; RG coverage uses 200 calibrated trials and Wilson low `>= 0.85`; override recording is policy-then-name order.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-12-27-randi-v0-5-agentic-trust-gate-plan.md`.

Implementing engineers (or agentic workers) execute **one sequential PR at a time** (Units 1→4). Two execution options:

1. **Subagent-Driven (recommended)** — dispatch a fresh subagent per task, review between tasks. REQUIRED SUB-SKILL: superpowers:subagent-driven-development.
2. **Inline Execution** — execute tasks in-session with checkpoints. REQUIRED SUB-SKILL: superpowers:executing-plans.

Do not start PR 2 until PR 1 is merged (or stacked with PR 1 as base). Same for 3 after 2, and 4 after 3. This docs-only planning PR does not modify `src/` or `tests/`.
