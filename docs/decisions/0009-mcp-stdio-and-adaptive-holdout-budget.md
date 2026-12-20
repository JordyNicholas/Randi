---
status: accepted
date: 2026-12-20
deciders: Jordy Nicholas
---

# MCP stdio transport, aggregate-only boundary, and adaptive holdout budget

## Context and Problem Statement

v0.2 can run a trusted holdout job (`randi run`) and publish aggregates on GitHub. v0.3 must let an optimizer or agent *query* that holdout without turning the MCP socket into a holdout dump. Adaptive reuse of a holdout "can easily lead to overfitting to the holdout set itself" ([Dwork et al., arXiv 1506.02629](https://arxiv.org/abs/1506.02629)). Thresholdout ([arXiv 1506.02629](https://arxiv.org/abs/1506.02629), [arXiv 1411.2664](https://arxiv.org/abs/1411.2664)) and The Ladder ([Blum & Hardt, arXiv 1502.04585](https://arxiv.org/abs/1502.04585)) are the named mechanisms in the product cut (ADR 0001).

How does Randi expose an MCP server that is zero-leak by construction, operator-bound, and honest about what the implemented mechanisms do and do not guarantee?

## Decision Drivers

* FR-21 / NFR-08 / SEC-02: MCP returns aggregates and gate decisions only. Holdout case text, prompts, expected/actual outputs, per-case scores, holdout `case_id`s, vault paths, and secrets must not appear in tool results, JSON-RPC errors, or stderr.
* NFR-02 / NFR-05: runtime remains Python `>=3.13` stdlib + `pydantic>=2.0`. No MCP SDK, no NumPy, no GPL/AGPL/LGPL.
* Operator binds `--config` / `--vault` / `--budget-db` / `--mechanism` / holdout inputs at process start. Callers cannot pass runner argv, vault paths, or budget DB paths as tool arguments.
* Budget state is atomic and monotonic in SQLite; exhaustion and corruption fail closed.
* Do not overclaim differential privacy or the papers' generalization theorems for a finite, operator-parameterized implementation.

## Considered Options

* Stdlib JSON-RPC 2.0 over stdio (newline-delimited) + Pydantic tool args + SQLite budget ledger + Thresholdout/Ladder in `domain/`
* Add an MCP SDK or FastMCP runtime dependency
* Return raw `GateReport` holdout pass rates without a query budget
* Claim (ε, δ)-DP because Laplace noise is used

## Decision Outcome

Chosen option: **"Stdlib JSON-RPC 2.0 stdio MCP + operator-bound config + domain Thresholdout/Ladder + atomic SQLite budget"**.

Layout:

* `domain/adaptive.py`, `domain/noise.py`, `domain/sanitize.py` — release rules, noise, leak projection.
* `ports.BudgetLedger` — `snapshot` / `transact` with the mechanism callback inside the lock.
* `adapters/sqlite_budget.py` — `isolation_level=None`, explicit `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK`, conservation check, fail-closed schema (`threshold_gamma` persisted).
* `adapters/mcp_stdio.py` — line-delimited JSON-RPC 2.0: `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`. Stdin is capped with `readline(max+1)` and chunked drain.
* `cli/mcp.py` — `randi mcp`.

### Consequences

* Good, because the only runtime MCP dependency is Pydantic (already required). Line length is capped (`65536` bytes) to bound stdin allocation.
* Good, because tool argument models use `extra="forbid"`. `adaptive_query` accepts only `visible_score`. Holdout aggregates are bound with `--holdout-score` or computed once from `--holdout-results` at startup.
* Good, because `ReleaseDecision.public_payload()` has no `holdout_score` field, and `sanitize_public_mapping` rejects forbidden keys and holdout-shaped strings before stdout.
* Bad, because this is **not** a drop-in implementation of the papers' theorems. See honesty caveats below.
* Bad, because a seeded RNG (`--rng seeded`, default seed `42`) is for tests and reproducibility, not the papers' private randomness. Production default is `--rng csprng`.

## Honesty caveats (do not overclaim)

Thresholdout in this tree follows Algorithm 1 / Sparse Vector Technique of [arXiv:1506.02629](https://arxiv.org/abs/1506.02629): persist `gamma ~ Lap(2σ)` (or N(0, (2σ)²) when `--noise gaussian`), refreshed only when a holdout query consumes budget; each query draws fresh `eta ~ Lap(4σ)` (Gaussian analogue: scale `4σ`); if `|holdout − visible| ≤ T + gamma + eta`, release the visible score and consume nothing; otherwise consume one budget unit, resample `gamma`, and release `holdout + Lap(σ)` (Gaussian analogue: scale `σ`). Budget 0 fail-closes on **every** query before noise sampling or any comparison against holdout, so a caller cannot reconstruct `holdout_score` by distinguishing `VISIBLE` from `"budget exhausted"`.

The Ladder follows the reusable-holdout *idea* of [arXiv:1502.04585](https://arxiv.org/abs/1502.04585): persist `R_best`; reveal a new η-grid floor only when the candidate holdout beats `R_best` by more than η; otherwise return `R_best` without the exact candidate score. Budget 0 likewise fail-closes before the `holdout > R_best + eta` test.

This implementation does **not** claim:

* (ε, δ)-differential privacy, or that operator-chosen σ / T / η match a published privacy accountant.
* The papers' generalization bounds for adaptive statistical queries on worst-case analysts.
* That `sigma=0` is a private mechanism (`sigma=0` is a deterministic test mode).
* That seeded `random.Random` is interchangeable with the cryptographic noise the analyses assume.

Budget accounting is **classic 1-unit-per-holdout-release**, not a Rényi or zCDP accountant. Finite samples, a single pre-bound holdout aggregate, and MCP-level validation are engineering controls. Treat them as such.

## Validation

* Domain tests: within-threshold visible release; over-threshold consume; persistent `gamma` across below-threshold queries and resample on spend; Ladder improve / no-improve; fail-closed at budget 0 even for exact-match / non-improving queries; public payload has no `holdout_score`.
* SQLite tests: conservation, reopen mismatch fail-closed, concurrent over-threshold queries cannot overspend (`BEGIN IMMEDIATE`), persisted `threshold_gamma`.
* MCP tests: initialize / tools/list / tools/call; hostile extra fields (`vault`, `case_id`, `holdout_score`) → invalid params; oversized lines and malformed JSON → parse error; strict `visible_score` / JSON-RPC `id`; no holdout phrase, vault path, or `case_id` in stdout.
* BDD: `tests/features/mcp_aggregates.feature`.
* `pyright` strict; `ruff`; license gate; domain still must not import `sqlite3` or adapters.

## Pros and Cons of the Options

### Stdlib JSON-RPC 2.0 + domain mechanisms + SQLite ledger

* Good, because it matches NFR-02 and the hexagonal cut (ADR 0002).
* Good, because operator-bound paths keep the MCP surface from becoming a remote shell or vault reader.
* Bad, because a hand-rolled MCP subset only implements the methods Randi needs (`initialize`, `ping`, `tools/list`, `tools/call`). Resources, prompts, and sampling are out of scope.

### MCP SDK / FastMCP

* Good, because protocol coverage would be broader.
* Bad, because it adds a runtime dependency and an extra leak surface (exception formatters, request logs).

### Unbudgeted GateReport over MCP

* Bad, because adaptive access to exact holdout pass rates is the overfitting channel Thresholdout exists to close.

### Claim DP because Laplace is used

* Bad, because σ, T, composition, and RNG are not calibrated to a published (ε, δ). Overclaiming would violate the project's citation rule (style guide).

## More Information

Tools:

| Tool | Arguments | Result |
|---|---|---|
| `budget_status` | `{}` | remaining / consumed / max / exhausted / mechanism (Ladder also `r_best`) |
| `adaptive_query` | `{visible_score}` | released aggregate, kind, budget remaining, consumed this query |
| `gate_summary` | `{}` | last sanitized release plus budget |

JSON-RPC errors are content-free (`Parse error`, `Invalid Request`, `Method not found`, `invalid request`, `budget exhausted`, `internal error`). `QueryBudgetExceeded` on `tools/call` is a tool result with `isError: true`, not a holdout dump.

Related: [ADR 0001](0001-positioning-license-and-scope.md), [ADR 0002](0002-hexagonal-architecture-and-gradual-ports.md), [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md), [ADR 0007](0007-trusted-execution-boundary.md).
