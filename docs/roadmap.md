# Roadmap

How-to for *when* work lands. Product cut: [ADR 0001](decisions/0001-positioning-license-and-scope.md). Ports: [ADR 0002](decisions/0002-hexagonal-architecture-and-gradual-ports.md).

Randi is a **library + CLI**. Trusted `randi run` is M3. The GitHub Action is M4 (rest of v0.2). Optimizer + MCP are v0.3+.

## v0.1 (M0–M2) — deterministic core

Token-free. Pure Python + Pydantic. No Action, no vault runner, no optimizer.

| Milestone | Done when |
|---|---|
| **M0** (this PR) | `uv` scaffold, hexagonal layout, CLI `--help`/`--version`, SHA-pinned CI, MADR ADRs, Diátaxis docs |
| **M1** | Domain contracts + JSONL schema + stats (paired percentile bootstrap, exact McNemar, pass^k, abstention, confident error) + decision engine + `randi compare` (JSONL, Markdown/JSON reporters). Tests use synthetic fixtures; SciPy cross-checks in the dev extra. `randi compare` is for local/`visible` runs only |
| **M2** | `ChangeInspector` + `DeepEvalImportAdapter` + synthetic structured-extraction demo (grounding/abstention) + scripted cheater ⇒ BLOCK. HMAC shingle **FPR on standard phrases remains unverified**. |

v0.1 ports: `EvalResultSource`, `ChangeInspector`, `Reporter`. M3 adds `AppRunner`, `Scorer`, `HoldoutVault`, `ResultCache` (`GitHubReporter` remains M4).

### DeepEval import (verified against 4.3.6)

Design review of `confident-ai/deepeval` 4.3.6 (`pyproject.toml`, commit `1257139`, 26 Nov 2026) and [evaluation flags docs](https://deepeval.com/docs/evaluation-flags-and-configs):

* `evaluate()` returns pydantic `EvaluationResult` with `test_results: List[TestResult]`.
* Export JSON uses camelCase aliases (`metricsData`, `actualOutput`, `tokenCost`, …).
* Unnamed cases become `test_case_{order}` — **positional, rejected** as `case_id`.
* Import mode is for `visible` or local use, not a trusted holdout producer.

`run` mode is v0.2.

## v0.2 — trusted runner and Action

### M3 — trusted execution core (this milestone)

* Isolated `AppRunner` (candidate subprocess: no vault/secrets, `shell=False`, timeout and output caps).
* `SqliteCache` keyed by immutable SHA-256 digests (`case_digest`, `runner_digest`, `scorer_digest`, `trial_index`, `schema_version`).
* `HoldoutVault` with a monotonic, fail-closed query counter.
* Built-in `json-exact` scorer (token-free) and `randi run`.
* Boundary documented in [ADR 0007](decisions/0007-trusted-execution-boundary.md).

### M4 — not in this tree

* `DeepEvalAdapter` `run` mode in the trusted job.
* Thin GitHub Action: install library, run CLI, comment aggregates, fail the job on BLOCK.
* Fork policy: no holdout on untrusted fork events; maintainer trigger on an **immutable commit SHA**. No `pull_request_target` + PR checkout.
* Action default: CLI exit `10` (INCONCLUSIVE) is a non-blocking warning.

**Validate in M4 (unverified #1):** GitHub Actions secret size limit, and whether a check can conclude `neutral`.

## v0.3+ — optimizer demo and MCP

* Demo/consumer optimizer loop (DSPy/GEPA). The gate still only judges; it does not propose the change.
* MCP server: aggregates only, never holdout text or per-case holdout feedback; query budget in the spirit of Thresholdout ([arXiv 1506.02629](https://arxiv.org/abs/1506.02629), [arXiv 1411.2664](https://arxiv.org/abs/1411.2664)) and The Ladder ([arXiv 1502.04585](https://arxiv.org/abs/1502.04585)).

LangGraph is not part of the core. If a demo uses it, it is optional orchestration.

## Unverified items

Copied here so the roadmap cannot “forget” them:

1. GitHub Actions secret size limit and `neutral` check conclusion — **v0.2**.
2. HMAC shingle false-positive rate on standard phrases — **not empirically calibrated** (M2 ships the mechanism; FPR is still unverified).
3. PyPI package name claim for `randi` — **before v0.1 release**.

## Explicitly later / out of scope

* Construct-validity checking (no tool can do this for you).
* Observability dashboards.
* Replacing unit tests.
* Holm correction for many guards (not sourced; not applied).
* Adaptive k / SPRT (mentioned in other READMEs; primary source not opened).
* Science magazine version of “the reusable holdout” (only the arXiv was opened).
