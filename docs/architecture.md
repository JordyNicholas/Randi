# Architecture

Randi is a hexagonal (ports-and-adapters) promotion gate. The domain is a pure function from paired eval results + tamper findings + policy to a verdict. I/O lives in adapters. Driving adapters (CLI, including trusted `randi run`, the thin GitHub Action in M4, and `randi mcp` in M5 / v0.4 M3 HTTP) call the same domain. v0.3 optimizer loops are **consumers** under `examples/optimizer_demo/` ([ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md)).

This document is **explanation** (Diátaxis). Binding decisions are in [docs/decisions/](decisions/). Requirements IDs are in [requirements.md](requirements.md).

## Layout

```
src/randi/
  domain/         # models, pairing, stats, policy — no subprocess/sqlite/adapters
  ports/          # typing.Protocol
  adapters/       # files, git, DeepEval import, sqlite, subprocess, reporters
  application/    # trusted orchestrator + adaptive query (depends on ports, not adapters)
  cli/            # argparse driving adapter
  py.typed
```

Gradual ports ([ADR 0002](decisions/0002-hexagonal-architecture-and-gradual-ports.md)):

* **v0.1 (M1/M2):** `EvalResultSource`, `ChangeInspector`, `Reporter`
* **M3:** `AppRunner`, `Scorer`, `HoldoutVault`, `ResultCache` ([ADR 0007](decisions/0007-trusted-execution-boundary.md))
* **M4:** `GitHubReporter` ([ADR 0008](decisions/0008-github-action-fork-policy-and-deepeval-run.md))
* **M5:** `BudgetLedger` ([ADR 0009](decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md))
* **M6:** no new port — optimizer demo consumes CLI/MCP ([ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md))

## Data flow (target)

```mermaid
flowchart LR
  subgraph Untrusted["Untrusted (PR / agent / optimizer)"]
    C[Candidate change]
  end
  subgraph Trusted["Trusted gate job"]
    I[ChangeInspector] --> P
    V[(HoldoutVault)] --> R
    R[AppRunner k trials] --> K[(ResultCache)]
    R --> S[Scorer]
    S --> J[CaseResult JSONL]
    J --> ST[Paired stats]
    ST --> P[Policy]
    P --> VD{Verdict}
  end
  C --> I
  C --> R
  VD --> REP[Reporter aggregates only]
```

`randi compare` still reads two eval-result sources that already exist (JSONL or DeepEval **import** JSON) and is for **local or `visible` runs**. Importing JSON produced *inside* a PR is not a trusted holdout path ([ADR 0002](decisions/0002-hexagonal-architecture-and-gradual-ports.md)). `randi run` is the trusted path: `HoldoutVault` → isolated `AppRunner` (k trials) → `Scorer` (`json-exact` or `DeepEvalRunAdapter`) → `ResultCache` → paired stats → `Policy`. The GitHub Action calls `randi check-github-event` before any holdout step, then `compare`/`run`, then `GitHubReporter` / `randi github-exit`. Optional `--diff` / `--changed-files` plus `VaultFingerprints` run `ChangeInspector` without giving it plaintext holdout. DeepEval import schema: [reference/deepeval-import.md](reference/deepeval-import.md). Fingerprints: [reference/vault-fingerprints.md](reference/vault-fingerprints.md).

## Domain snapshot (M1–M6)

See [ADR 0003](decisions/0003-pydantic-domain-contracts-and-zero-leak.md) and [ADR 0004](decisions/0004-pure-python-statistical-core.md).

* Frozen Pydantic models, `extra="forbid"`, `schema_version: Literal[1]`.
* `CaseResult` has **no** `output` field (zero-leak by construction).
* Splits `{visible, holdout, canary}` are disjoint by `case_id`; `is_protected` is orthogonal.
* Pairing is on `case_id` with equal `k >= 1` trials.
* Percentile paired bootstrap (`n_resamples=9999`, `seed=42`); exact McNemar via `math.comb`; pass^k; `abstention_rate` and `confident_error_rate`. Holm–Bonferroni (Holm 1979) over two families: `guardrail_metrics` and pre-declared `slices` ([ADR 0012](decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)).
* Vault epochs: monotonic `epoch_id`, per-epoch HMAC key, digest-only rotation ledger, isolated SQLite budgets ([ADR 0013](decisions/0013-holdout-vault-epochs-and-auditable-rotation.md)).
* `ChangeInspector` (`DiffInspector`) matches protected globs and HMAC-SHA256 shingles. Fingerprint FPR was **empirically calibrated on a synthetic corpus** ([ADR 0011](decisions/0011-hmac-shingle-fpr-calibration.md)); that is not a production-corpus guarantee.
* Trusted execution (M3): scrubbed `SubprocessAppRunner`, digest-keyed `SqliteCache`, `JsonlHoldoutVault` query counter, `json-exact` scorer. `SealedCase` stays inside the trusted orchestrator and is never rendered.
* M4: `GitHubReporter` (step summary, sticky PR comment, optional Check Run), fail-closed fork policy, optional `DeepEvalRunAdapter` (`--scorer deepeval`).
* M5: stdio JSON-RPC 2.0 MCP (`randi mcp`) exposes `budget_status`, `adaptive_query`, and `gate_summary` only. Thresholdout and The Ladder live in `domain/`; the SQLite budget ledger is atomic and fail-closed. Responses are aggregates only ([ADR 0009](decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md)).
* M6: `examples/optimizer_demo/` is a DSPy/GEPA-style consumer. It is not imported by `src/randi/` ([ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md)).
* v0.4 M1: `GuardrailResult` / `SliceSummary` on `GateReport`; `randi vault rotate` and `randi vault epochs`.
* v0.4 M2: `randi import promptfoo|openai-evals|ragas` zero-dep artifact importers ([ADR 0014](decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md)).
* v0.4 M3: `randi run --max-workers` (`ThreadPoolExecutor`, 1..32, deterministic `(case_id, variant, trial)` order) and loopback MCP Streamable HTTP (`randi mcp --transport http`, stdlib `ThreadingHTTPServer`, SEP-3609 stateless JSON) ([ADR 0015](decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)). SQLite uses WAL + `busy_timeout=5000`.

## Verdicts

Precedence ([ADR 0005](decisions/0005-decision-policy-precedence-and-exit-codes.md)):

**BLOCK (tamper) > BLOCK (protected/guard/regression) > INCONCLUSIVE > APPROVE**

CLI exit codes: `0` APPROVE, `10` INCONCLUSIVE, `20` BLOCK, `2` usage/contract/infra. `--strict` maps `10→20`; `--allow-inconclusive` maps `10→0`.

## Security boundaries

[ADR 0006](decisions/0006-change-inspector-and-security-controls.md), [ADR 0007](decisions/0007-trusted-execution-boundary.md), [ADR 0008](decisions/0008-github-action-fork-policy-and-deepeval-run.md), [ADR 0009](decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md), [ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md), and [ADR 0015](decisions/0015-bounded-concurrency-and-loopback-mcp-http.md): origin-aware inspection, HMAC-SHA256 vault fingerprints (no plaintext holdout to the inspector), pinned Action SHAs, `shell=False`, scrubbed candidate subprocess, digest-keyed SQLite cache, fail-closed vault query counter, Markdown escaping, `gate.toml` path checks, fail-closed fork policy, aggregates-only GitHub reporting, operator-bound MCP with a Thresholdout/Ladder query budget, loopback-only HTTP MCP with Host/Origin allowlists, optimizer loops outside the core. Milestone security audits live **outside** this repo.

## What is not in the core

* DSPy / GEPA / LangGraph (demo consumer only; [ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md)).
* DeepEval as a runtime dependency of the core (`DeepEvalImportAdapter` reads JSON only; `DeepEvalRunAdapter` lazy-imports `deepeval` or uses injected metrics).
* Promptfoo, OpenAI Evals, and Ragas as runtime dependencies (`randi import` reads JSON/JSONL/CSV only).
* NumPy / SciPy at runtime (dev/test cross-checks only).
