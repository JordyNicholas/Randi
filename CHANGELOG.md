# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] - 2026-12-21

Alpha cut of Holm–Bonferroni guardrails and pre-declared slices, auditable
holdout vault epochs, zero-dep artifact importers, bounded trusted-run
concurrency, and loopback MCP Streamable HTTP (PRs #15–#21). Runtime remains
the Python standard library plus `pydantic>=2.0`.

### Added

- Holm–Bonferroni multiple-testing correction in two families: global
  `guardrail_metrics` and pre-declared `slices` (each with its own
  alpha, default `0.05`). Combined bound
  `FWER_total <= alpha_guardrails + alpha_slices` by Boole's inequality
  ([ADR 0012](docs/decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md),
  PRs #15–#16). Defaults: `min_slice_n = 20` (validation floor `10`),
  `strict_slices = False` (insufficient n is a warning; `True` is
  fail-closed `INCONCLUSIVE`). Undeclared slice tags are ignored.
- `randi vault rotate` and `randi vault epochs`: monotonic `epoch_id`,
  fresh HMAC key, isolated query/adaptive budget, digest-only ledger,
  fail-closed overlap unless `--allow-overlap --reason`
  ([ADR 0013](docs/decisions/0013-holdout-vault-epochs-and-auditable-rotation.md),
  PRs #15–#16).
- Zero-dep artifact importers: `randi import promptfoo`,
  `randi import openai-evals`, and `randi import ragas` map static
  JSON/JSONL/CSV exports to paired `CaseResult` JSONL without adding
  runtime dependencies
  ([ADR 0014](docs/decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md),
  PRs #17, #19). Explicit `case_id` is required; optional `--slice-field`
  feeds pre-declared slices. Shared DoS/path controls: byte, line,
  nesting, and int-digit caps; content-free errors.
- Bounded trusted-run concurrency: `randi run --max-workers` (`1..32`,
  default `1`) uses stdlib `ThreadPoolExecutor` and sorts results by
  `(case_id, variant, trial)` so the gate verdict matches sequential
  execution
  ([ADR 0015](docs/decisions/0015-bounded-concurrency-and-loopback-mcp-http.md),
  PRs #20–#21). Preserves `env_scrub` isolation; records `latency_ms` /
  `cost_usd` when finite and non-negative.
- Loopback MCP Streamable HTTP: `randi mcp --transport http` on
  `127.0.0.1` / `::1` only (SEP-3609 stateless JSON `POST /mcp`,
  `BoundedSemaphore(64)`). Stdio remains the default transport.

### Changed

- Package version `0.4.0`.

### Security

- HTTP MCP fail-closes non-loopback `--host`, rejects DNS-rebinding
  `Host` headers and disallowed `Origin`s with `403`, caps JSON bodies
  at 1 MiB (`413`), and never emits `Mcp-Session-Id` or holdout content.
- HTTP/1.1 error responses set `Connection: close` so unread bodies
  cannot be parsed as a smuggled next request; duplicate `Host` /
  `Origin` / `Content-Length` / `Transfer-Encoding` / `Content-Type`
  headers are rejected (duplicate `Content-Type` is `400`; missing or
  non-JSON `Content-Type` is `415`); non-ASCII `Content-Length` is
  `400` without a stderr traceback. Malformed request lines and
  unsupported HTTP versions receive a content-free `400` / `505`.
- SQLite connections set `PRAGMA journal_mode=WAL` and
  `PRAGMA busy_timeout=5000` so concurrent workers and HTTP requests
  cannot corrupt the budget ledger or result cache.

## [0.3.0] - 2026-12-20

Alpha cut of the MCP adaptive-budget oracle, optimizer consumer demo,
empirical shingle calibration, QA suite, and measured stdlib-only
performance work (PRs #6–#12). Runtime remains the Python standard
library plus `pydantic>=2.0`.

### Added

- Stdio MCP server (`randi mcp`) with Thresholdout and Ladder query
  budget. Tools return released aggregates and budget status only
  ([ADR 0009](docs/decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md),
  PR #6).
- Deterministic optimizer *consumer* demo under
  `examples/optimizer_demo/` (DSPy/GEPA-style loop outside `src/randi/`;
  the gate still only judges)
  ([ADR 0010](docs/decisions/0010-optimizer-as-consumer-not-the-gate.md),
  PR #7).
- Empirical HMAC shingle FPR calibration on a labeled synthetic corpus
  ([ADR 0011](docs/decisions/0011-hmac-shingle-fpr-calibration.md),
  PR #8). Production defaults stay `k=5`, `min_hits=1`, FPR `0/64`, TPR
  `96/96`.
- Comprehensive QA suite: Hypothesis properties, BDD features, stress
  and adversarial tests, and an 85% branch+line CI gate (measured
  coverage above 90%) (PR #10).
- Stdlib-only benchmark harness (`scripts/benchmark_randi.py`) and
  methodology in [docs/performance.md](docs/performance.md) (PR #11).
  One untimed warmup, `repeats >= 5` for fast/medium suites, median /
  min / max reporting (PR #12).

### Changed

- Measured optimizations that keep seeded `paired_percentile_bootstrap`
  pins bit-identical: `hmac.HMAC.copy()` in `unique_shingle_digests`,
  ASCII fast path in `normalize_text`, WAL pragma once per connection,
  bootstrap inner-loop locals, calibration digest cache per `k`
  (PR #11).
- Development status classifier: Pre-Alpha → Alpha. Package version
  `0.3.0`.

### Security

- Fail-closed path reads (`O_NONBLOCK`, `S_ISREG`, looped bounded
  reads), invisible Unicode token splitters including supplementary
  variation selectors `U+E0100..U+E01EF`, content-free JSONL and MCP
  errors, SQLite WAL / SIGKILL crash recovery tests (PRs #9–#12).
- Errors, logs, and benchmarks stay content-free: no holdout plaintext,
  HMAC keys, or HMAC digests.

## [0.2.0] - 2026-12-18

Trusted holdout execution and GitHub Action (PRs #4–#5).

### Added

- Isolated `AppRunner`, `SqliteCache`, `HoldoutVault` query counter, and
  `randi run` ([ADR 0007](docs/decisions/0007-trusted-execution-boundary.md),
  PR #4).
- Thin composite GitHub Action ([`action.yml`](action.yml)), SEC-01 fork
  policy (`randi check-github-event`), stdlib `GitHubReporter`, and
  optional `DeepEvalRunAdapter` (`deepeval` is never a runtime
  dependency)
  ([ADR 0008](docs/decisions/0008-github-action-fork-policy-and-deepeval-run.md),
  PR #5).

## [0.1.0] - 2026-12-18

Initial anti-Goodhart promotion gate core (PRs #1–#3).

### Added

- `uv` scaffold, hexagonal layout, CLI `--help` / `--version`,
  SHA-pinned CI, and ADRs
  [0001](docs/decisions/0001-positioning-license-and-scope.md)–[0006](docs/decisions/0006-change-inspector-and-security-controls.md)
  (PR #1).
- Domain contracts, paired percentile bootstrap, exact McNemar, decision
  engine, and `randi compare` (PR #2).
- `ChangeInspector`, HMAC shingle holdout-vault leakage detector,
  `DeepEvalImportAdapter`, and the synthetic structured-extraction demo
  (PR #3).

[Unreleased]: https://github.com/JordyNicholas/Randi/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/JordyNicholas/Randi/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/JordyNicholas/Randi/releases/tag/v0.3.0
