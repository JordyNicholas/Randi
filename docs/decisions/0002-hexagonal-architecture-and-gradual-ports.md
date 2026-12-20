---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# Hexagonal architecture and gradual ports

## Context and Problem Statement

The gate must compare baseline vs candidate, inspect diffs, and later run apps, score outputs, seal holdout, cache results, and comment on GitHub. If domain code imports Git, DeepEval, SQLite, or GitHub HTTP types, the core cannot be tested without those systems and cannot be reused from a CLI, an Action, or an MCP server.

Which ports exist in v0.1, and which are only documented until v0.2?

## Decision Drivers

* Domain purity: statistical policy has no I/O.
* Testability without tokens in v0.1.
* YAGNI: dead v0.2 stubs rot and imply a false surface.
* Dependency inversion via `typing.Protocol` (stdlib; no extra runtime framework).

## Considered Options

* Hexagonal architecture with gradual ports (v0.1 implements three ports; v0.2 ports documented only)
* Hexagonal architecture with every port stubbed in M0
* Layered package by technical role without ports
* Import DeepEval / Git / GitHub types into the domain

## Decision Outcome

Chosen option: **"Hexagonal architecture with gradual ports"**, because v0.1 can ship `randi compare` against already-produced eval results without pretending to run apps or seal a vault.

Layout under `src/randi/`:

* `domain/` — models, pairing, stats, policy (M1+).
* `ports/` — `typing.Protocol` contracts.
* `adapters/` — I/O and vendor SDKs.
* `cli/` — driving adapter (argparse).

### Consequences

* Good, because M1/M2 can implement JSONL compare + inspector + reporter without AppRunner.
* Good, because a later GitHub Action or MCP server is another driving adapter over the same domain.
* Bad, because callers must wait until v0.2 for `AppRunner` / `HoldoutVault` / `ResultCache`.
* Bad, because "documented but not in the tree" requires discipline in reviews.

## Validation

* M0 contains the package layout and does **not** add v0.2 Protocol stubs.
* M1/M2 add only `EvalResultSource`, `ChangeInspector`, and `Reporter`.
* Domain modules must not import `adapters`, Git, DeepEval, SQLite, or HTTP clients (enforced in review; automated import-lints may follow).

## Pros and Cons of the Options

### Hexagonal architecture with gradual ports

v0.1 ports (implemented in M1/M2):

| Port | Role |
|---|---|
| `EvalResultSource` | Read already-produced per-case results (JSONL, DeepEval `import`) |
| `ChangeInspector` | Origin-aware diff + copy checks |
| `Reporter` | Markdown and JSON (aggregates only) |

v0.2 ports (M3 implements the first four; M4 implements `GitHubReporter`):

| Port | Role |
|---|---|
| `AppRunner` | Run baseline/candidate on the same cases, k trials |
| `Scorer` | Score an output; may delegate to DeepEval metrics |
| `HoldoutVault` | Sealed cases + query counter |
| `ResultCache` | Per-case cache |
| `GitHubReporter` | PR comment wrapper used only by the Action |

* Good, because v0.1 is a real compare tool, not a wall of `NotImplementedError`.
* Bad, because the full data-flow diagram is only realized in v0.2.

### Stub every port in M0

* Good, because the target graph is visible in code.
* Bad, because empty Protocols become a fake API and a maintenance tax.

### Layered package without ports

* Good, because fewer files.
* Bad, because DeepEval and Git leak inward the first time someone "just imports" them.

### Domain imports vendors

* Bad, because the statistical core would require DeepEval to unit-test pairing.

## More Information

Trusted vs untrusted context (v0.2): holdout results must be produced by a trusted gate job. A JSON file produced inside a PR can be forged. The DeepEval **import** adapter is for the `visible` split or local use; **run** mode is the trusted path (DeepEval 4.3.6 contract notes live in [docs/roadmap.md](../roadmap.md)).

Driving adapters: CLI; GitHub Action in v0.2; MCP stdio in M5 ([ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md)). LangGraph is not part of the core (optional demo loop only, if used at all). M5 adds port `BudgetLedger`.

Related: [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md), [ADR 0006](0006-change-inspector-and-security-controls.md).
