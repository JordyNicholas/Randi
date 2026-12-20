---
status: accepted
date: 2026-12-20
deciders: Jordy Nicholas
---

# Optimizer loops consume Randi; they do not live in the gate

## Context and Problem Statement

v0.3 must show a DSPy/GEPA-style optimizer using Randi (FR-20) now that M5
exposes `randi mcp` (FR-21, [ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md)).
Published optimizer loops treat a development metric as the objective
([arXiv 2511.18619](https://arxiv.org/abs/2511.18619)). Adaptive reuse of a
holdout overfits the holdout itself
([Dwork et al., arXiv 1506.02629](https://arxiv.org/abs/1506.02629)).
rsi-loop's visible-only gate was memorized in 7 of 10 seeds.

Where does the optimizer live so Randi remains a promotion *gate* (ADR 0001)
without adding DSPy, GEPA, LangGraph, or any LLM runtime dependency (NFR-02)?

## Decision Drivers

* FR-20 / ADR 0001: the gate only judges. It never proposes the next prompt,
  config, or agent-code patch.
* NFR-02 / NFR-05: runtime stays Python `>=3.13` stdlib + `pydantic>=2.0`.
  `dspy`, `gepa`, and LangGraph must not appear in `pyproject.toml`.
* Zero-leak: the optimizer sees the `visible` split and MCP aggregate/budget
  payloads only. It never opens the holdout vault.
* SEC-03: subprocess calls use `shell=False`.
* CI must run the demo 100% deterministically and token-free.

## Considered Options

* Consumer-only demo under `examples/optimizer_demo/` calling public CLI/MCP
* Embed a DSPy/GEPA loop in `src/randi/`
* Optional extra that installs `dspy` / `gepa` for a "real" optimizer

## Decision Outcome

Chosen option: **"Consumer-only demo + public surfaces (`randi mcp`, `randi
compare` / `randi run`)"**.

Layout:

* `examples/optimizer_demo/search.py` — untrusted GEPA-style discrete mutations
  of an extraction config. Loads `visible.jsonl` only.
* `examples/optimizer_demo/mcp_client.py` — line-delimited JSON-RPC 2.0 client
  for an already-running `randi mcp` child (`shell=False`).
* `examples/optimizer_demo/run_demo.py` — trusted *operator harness*: binds
  `--holdout-score` on the MCP argv, runs search, submits the finalist to
  `randi compare`.
* `examples/optimizer_demo/extract.py` — deterministic extractor, also valid as
  `randi run` candidate argv.
* Tutorial: [docs/tutorials/optimizer-demo.md](../tutorials/optimizer-demo.md).

Two scripted trajectories:

* **generalize** — mutations that also match holdout `SUPPLIER` aliases.
  MCP releases `visible` (scores agree). Gate **APPROVE**.
* **overfit** — lookup table of visible texts. Visible → 1.0, holdout protected
  cases regress. MCP Thresholdout spends the budget, then fail-closes at 0.
  Gate **BLOCK** (`PROTECTED_REGRESSION`, `GOODHART_DIVERGENCE`).

### Consequences

* Good, because Dupin, DSPy, GEPA, or any other optimizer can consume the same
  public surfaces without a Randi release that vendors those libraries.
* Good, because CI stays token-free and the runtime license gate stays stdlib +
  Pydantic.
* Bad, because the demo is not a drop-in of Stanford DSPy or the GEPA paper's
  LLM mutator. Documented integration is the contract; the in-tree loop is a
  discrete, deterministic stand-in.
* Bad, because M5 MCP binds **one** holdout aggregate at process start. A
  multi-candidate production loop either starts a new operator-bound MCP
  session per candidate inside the trusted job, or treats one bound statistic
  as a budgeted reuse oracle during search. Tool arguments still cannot pass
  vault paths or `holdout_score`.

## Honesty caveats (do not overclaim)

* This is not a measured DSPy/GEPA benchmark. Pass rates are synthetic.
* Thresholdout/Ladder guarantees remain those of ADR 0009 (mechanism, not a
  differential-privacy theorem). `sigma=0` in the demo is deterministic test
  mode.
* `randi compare` on operator-materialized JSONL is the same `GateReport` as
  `randi run`. The tutorial also shows `randi run` argv. Compare remains for
  local or already-produced results; trusted holdout execution is still
  `randi run` (ADR 0007).

## Validation

* Unit + BDD: generalize → APPROVE; overfit → budget exhausted + BLOCK.
* Untrusted modules (`search.py`, `mcp_client.py`, `extract.py`) do not
  mention `holdout_vault` or the synthetic holdout trap phrase.
* P7–P9 M5 follow-ups: overlong-line drain, `schema_version` column, startup
  stderr allowlist.
* `pyright` strict; `ruff`; license gate; no `dspy`/`gepa`/`langgraph` in
  runtime dependencies.

## Pros and Cons of the Options

### Consumer-only demo

* Good, because it matches ADR 0001 ("the gate does not propose the change").
* Good, because hexagonal boundaries stay intact (ADR 0002): MCP and CLI are
  driving adapters; the optimizer is outside the package.
* Bad, because users who want an in-process `randi.optimize(...)` will not find
  it. That absence is the product.

### Embed DSPy/GEPA in `src/randi/`

* Bad, because the gate would propose candidates and take an LLM/heavy
  dependency, violating FR-20, NFR-02, and ADR 0001.

### Optional extra with `dspy`

* Bad, because CI could not stay token-free without a second, still-required
  deterministic stand-in. The extra would not remove the need for this demo.

## More Information

Related: [ADR 0001](0001-positioning-license-and-scope.md),
[ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md).
Sources that motivate a consumer-only gate: Darwin Gödel Machine
([arXiv 2505.22954](https://arxiv.org/html/2505.22954v3)), rsi-loop README,
prompt-optimization train/test gap ([arXiv 2511.18619](https://arxiv.org/abs/2511.18619)),
Thresholdout ([arXiv 1506.02629](https://arxiv.org/abs/1506.02629)).
