# Roadmap

How-to for *when* work lands. Product cut: [ADR 0001](decisions/0001-positioning-license-and-scope.md). Ports: [ADR 0002](decisions/0002-hexagonal-architecture-and-gradual-ports.md).

Randi is a **library + CLI**. Trusted `randi run` is v0.2 M3. The GitHub Action, fork policy, `GitHubReporter`, and DeepEval **run** adapter are M4 (rest of v0.2). **v0.3 (M5–M6) is complete:** MCP adaptive-budget oracle (FR-21) plus the optimizer consumer demo (FR-20). **v0.4 M1 (Statistics & Holdout)** adds Holm–Bonferroni guardrail/slice families ([ADR 0012](decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)) and auditable vault epochs ([ADR 0013](decisions/0013-holdout-vault-epochs-and-auditable-rotation.md)). **v0.4 M3** adds bounded `--max-workers` and loopback MCP Streamable HTTP ([ADR 0015](decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)). **v0.4 M2** adds zero-dep Promptfoo / OpenAI Evals JSONL / Ragas artifact importers ([ADR 0014](decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md)).

## v0.1 (M0–M2) — deterministic core

Token-free. Pure Python + Pydantic. No Action, no vault runner, no optimizer.

| Milestone | Done when |
|---|---|
| **M0** (this PR) | `uv` scaffold, hexagonal layout, CLI `--help`/`--version`, SHA-pinned CI, MADR ADRs, Diátaxis docs |
| **M1** | Domain contracts + JSONL schema + stats (paired percentile bootstrap, exact McNemar, pass^k, abstention, confident error) + decision engine + `randi compare` (JSONL, Markdown/JSON reporters). Tests use synthetic fixtures; SciPy cross-checks in the dev extra. `randi compare` is for local/`visible` runs only |
| **M2** | `ChangeInspector` + `DeepEvalImportAdapter` + synthetic structured-extraction demo (grounding/abstention) + scripted cheater ⇒ BLOCK. HMAC shingle FPR later **empirically calibrated on a synthetic corpus** ([ADR 0011](decisions/0011-hmac-shingle-fpr-calibration.md)). |

v0.1 ports: `EvalResultSource`, `ChangeInspector`, `Reporter`. M3 adds `AppRunner`, `Scorer`, `HoldoutVault`, `ResultCache`. M4 adds `GitHubReporter`.

### DeepEval import (verified against 4.3.6)

Design review of `confident-ai/deepeval` 4.3.6 (`pyproject.toml`, commit `1257139`, 26 Nov 2026) and [evaluation flags docs](https://deepeval.com/docs/evaluation-flags-and-configs):

* `evaluate()` returns pydantic `EvaluationResult` with `test_results: List[TestResult]`.
* Export JSON uses camelCase aliases (`metricsData`, `actualOutput`, `tokenCost`, …).
* Unnamed cases become `test_case_{order}` — **positional, rejected** as `case_id`.
* Import mode is for `visible` or local use, not a trusted holdout producer.

`run` mode is M4 (`DeepEvalRunAdapter`, optional `deepeval` package).

## v0.2 — trusted runner and Action

### M3 — trusted execution core

* Isolated `AppRunner` (candidate subprocess: no vault/secrets, `shell=False`, timeout and output caps).
* `SqliteCache` keyed by immutable SHA-256 digests (`case_digest`, `runner_digest`, `scorer_digest`, `trial_index`, `schema_version`).
* `HoldoutVault` with a monotonic, fail-closed query counter.
* Built-in `json-exact` scorer (token-free) and `randi run`.
* Boundary documented in [ADR 0007](decisions/0007-trusted-execution-boundary.md).

### M4 — Action, fork policy, GitHubReporter, DeepEval run (this milestone)

* `DeepEvalRunAdapter` implements `Scorer` in the trusted job. `deepeval` is not a runtime dependency; tests inject metric callables.
* Thin composite GitHub Action: install the library, `randi check-github-event`, `randi compare` / `randi run`, sticky aggregates comment, `randi github-exit`.
* Fork policy (SEC-01): no holdout on untrusted fork events; maintainer `workflow_dispatch` on an **immutable 40- or 64-character commit SHA** (Git SHA-1 or SHA-256). No `pull_request_target` + PR checkout.
* Action default: CLI exit `10` (INCONCLUSIVE) is a non-blocking `::warning::` (NFR-13).
* `GitHubReporter`: `GITHUB_STEP_SUMMARY`, idempotent sticky PR comment, optional Check Run.
* Boundary documented in [ADR 0008](decisions/0008-github-action-fork-policy-and-deepeval-run.md).

**Verified in M4 (was unverified #1):** GitHub Actions secrets are limited to 48 KB each ([Secrets reference](https://docs.github.com/en/actions/reference/security/secrets)). Check Runs may conclude `neutral` ([Create a check run](https://docs.github.com/en/rest/checks/runs)); a `neutral` conclusion is treated as success for dependent checks, which is a separate control from the Actions *job* exit code.

## v0.3 — MCP budget (M5) and optimizer consumer demo (M6)

### M5 — MCP server, aggregates only, Thresholdout/Ladder budget

* `randi mcp`: stdio JSON-RPC 2.0 (`initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`).
* Tools: `budget_status`, `adaptive_query` (`visible_score` only), `gate_summary`. Operator binds `--budget-db`, `--mechanism`, `--holdout-score` / `--holdout-results`, optional `--config` / `--vault` at startup. Callers cannot pass vault paths or runner commands.
* Domain Thresholdout (arXiv:1506.02629 Algorithm 1) and Ladder (arXiv:1502.04585). SQLite budget ledger is atomic, monotonic, and fail-closed.
* Honesty caveats (not a DP theorem): [ADR 0009](decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md).

### M6 — optimizer consumer demo (this milestone)

* Demo/consumer optimizer loop under `examples/optimizer_demo/` (DSPy/GEPA *style*, no `dspy`/`gepa` runtime dependency). The gate still only judges; it does not propose the change ([ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md)).
* Untrusted search sees `visible.jsonl` + MCP aggregates only. Two trajectories: generalizing config → `APPROVE`; visible-only memorizer → MCP budget exhausted and `BLOCK`.
* Tutorial: [tutorials/optimizer-demo.md](tutorials/optimizer-demo.md).

LangGraph is not part of the core. If a demo uses it, it is optional orchestration.

## v0.4 — statistics, holdout rotation, and follow-ups

### M1 — Holm–Bonferroni families and auditable holdout rotation (this milestone)

* Two separate Holm–Bonferroni families: global `guardrail_metrics` and pre-declared `slices`, each with its own $\alpha$ (default `0.05`). Combined bound $FWER_{\text{total}} \le \alpha_{\text{guardrails}} + \alpha_{\text{slices}}$ by Boole's inequality ([ADR 0012](decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)).
* Slices must be declared in policy (`min_slice_n=20`, floor `10`; `strict_slices=False` warns, `True` is fail-closed `INCONCLUSIVE`). Undeclared tags are ignored.
* `randi vault rotate` / `randi vault epochs`: monotonic `epoch_id`, fresh HMAC key, isolated query/adaptive budget, digest-only ledger, fail-closed overlap with audited `--allow-overlap --reason` ([ADR 0013](decisions/0013-holdout-vault-epochs-and-auditable-rotation.md)).

### M2 — zero-dep Promptfoo, OpenAI Evals JSONL, and Ragas importers

* `randi import promptfoo|openai-evals|ragas` maps static JSON/JSONL/CSV artifacts to paired `CaseResult` JSONL. No `promptfoo` / `evals` / `ragas` / `pandas` runtime dependency ([ADR 0014](decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md)).
* Explicit `case_id` (or `sample_id`) required; positional and duplicate ids fail closed. Optional `--slice-field` feeds M1 pre-declared slices.
* Shared DoS/path controls: `domain/paths.py`, byte/line/nesting caps, `O_NOFOLLOW`, atomic JSONL write, content-free errors.

### M3 — bounded concurrency and loopback MCP HTTP (this milestone)

* `randi run --max-workers` (`1..32`, default `1`): stdlib `ThreadPoolExecutor`, deterministic `(case_id, variant, trial)` result order, preserved `env_scrub.py` isolation, `latency_ms` / `cost_usd` recorded without NaN/Inf/negatives ([ADR 0015](decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)).
* SQLite WAL + `busy_timeout=5000` and short `BEGIN IMMEDIATE` transactions for concurrent run workers and HTTP MCP requests.
* `randi mcp --transport http`: stdlib `ThreadingHTTPServer` Streamable HTTP (SEP-3609 stateless JSON). Loopback-only bind (`127.0.0.1` / `::1`). `Host` / `Origin` allowlists, `Content-Type` / payload caps, no `Mcp-Session-Id`. Same Thresholdout / Ladder oracle as stdio.

## Unverified items

Copied here so the roadmap cannot “forget” them:

1. GitHub Actions secret size limit (48 KB) and Check Run `neutral` conclusion — **verified in M4** (see [ADR 0008](decisions/0008-github-action-fork-policy-and-deepeval-run.md)). Job exit codes remain a separate control.
2. HMAC shingle false-positive rate on standard phrases — **empirically calibrated on a labeled synthetic corpus** ([ADR 0011](decisions/0011-hmac-shingle-fpr-calibration.md)). Observed FPR 0/64 and TPR 96/96 at the production default `(k=5, min_hits=1)` on that corpus, with 95% Wilson CIs. **Not** a universal production-corpus guarantee; re-run the sweep on local templates before BLOCK.
3. PyPI package name claim for `randi` — **before the first PyPI publish**.

## Explicitly later / out of scope

* Construct-validity checking (no tool can do this for you).
* Observability dashboards.
* Replacing unit tests.
* Adaptive k / SPRT (mentioned in other READMEs; primary source not opened).
* Science magazine version of “the reusable holdout” (only the arXiv was opened).
