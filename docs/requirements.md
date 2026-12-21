# Requirements

Traceable functional requirements (FR), non-functional requirements (NFR), and security controls (SEC). This is **reference** (Diátaxis). IDs are stable; implementations land in the milestone column. Do not treat unverified items as requirements with a green status.

Binding decisions: [docs/decisions/](decisions/). Glossary: [glossary.md](glossary.md).

## Functional requirements

| ID | Requirement | Milestone | ADR |
|---|---|---|---|
| FR-01 | Compare baseline vs candidate **black-box** on the **same** `case_id`s with equal `k >= 1` trials | M1 | 0003 |
| FR-02 | Emit exactly one verdict: `APPROVE`, `INCONCLUSIVE`, or `BLOCK` | M1 | 0005 |
| FR-03 | Precedence is BLOCK (tamper) > BLOCK (protected/guard/regression) > INCONCLUSIVE > APPROVE | M1 | 0005 |
| FR-04 | Report paired Δ with percentile bootstrap CI (`n_resamples=9999`, `seed=42`) | M1 | 0004 |
| FR-05 | Report exact McNemar (`b`, `c`, p-value via `math.comb`) for binary per-case outcomes | M1 | 0004 |
| FR-06 | Report pass^k using the τ-bench unbiased estimator | M1 | 0004 |
| FR-07 | Report `abstention_rate = n_abstained / n_valid` and `confident_error_rate = n_incorrect / n_valid` | M1 | 0003, 0004 |
| FR-08 | `is_protected` regression: `pass_rate_candidate < pass_rate_baseline` on the protected subset ⇒ BLOCK | M1 | 0005 |
| FR-09 | `randi compare` reads two `EvalResultSource`s (JSONL in M1; DeepEval import in M2) and prints a `GateReport` | M1 | 0002 |
| FR-10 | `ChangeInspector` is origin-aware: `prompt_or_config`, `agent_code`, `unknown` | M2 | 0006 |
| FR-11 | Protected path globs: touching evals/metrics/eval tests/`gate.toml`/data ⇒ BLOCK | M2 | 0006 |
| FR-12 | Vault copy checks use `VaultFingerprints` (keyed HMAC-SHA256 shingles), not plaintext holdout | M2 | 0006 |
| FR-13 | DeepEval **import** adapter maps `test_run` JSON; rejects positional `test_case_<n>` names | M2 | 0002, 0003 |
| FR-14 | Synthetic structured-extraction demo with grounding/abstention and a scripted cheater blocked by the gate | M2 | 0001 |
| FR-15 | Isolated `AppRunner` runs baseline and candidate, k trials, trusted context | M3 | 0002, 0007 |
| FR-16 | `SqliteCache` keyed by immutable digests | M3 | 0006, 0007 |
| FR-17 | `HoldoutVault` with query counter | M3 | 0002, 0007 |
| FR-18 | DeepEvalAdapter **run** mode in the trusted job | M4 | 0002, 0008 |
| FR-19 | Thin GitHub Action wraps the CLI, comments aggregates, applies fork policy | M4 | 0001, 0005, 0006, 0008 |
| FR-20 | Optimizer loop (DSPy/GEPA) as a demo/consumer, not as the gate | M6 | 0001, 0010 |
| FR-21 | MCP server exposes aggregates only, with Thresholdout/Ladder query budget | M5 | 0001, 0009 |
| FR-22 | Holm–Bonferroni over two families: `guardrail_metrics` and pre-declared `slices` | v0.4 M1 | 0012 |
| FR-23 | Auditable holdout rotation: monotonic epochs, fresh HMAC key, isolated budget, fail-closed overlap | v0.4 M1 | 0013 |
| FR-24 | Zero-dep Promptfoo, OpenAI Evals JSONL, and Ragas artifact importers (`randi import`) emit `CaseResult` JSONL | v0.4 M2 | 0014 |
| FR-25 | `randi run --max-workers` (`1..32`, default `1`) runs sealed cases concurrently with deterministic `(case_id, variant, trial)` order | v0.4 M3 | 0015 |
| FR-26 | `randi mcp --transport http` serves the stdio MCP oracle over loopback Streamable HTTP | v0.4 M3 | 0015 |

## Non-functional requirements

| ID | Requirement | Milestone | ADR |
|---|---|---|---|
| NFR-01 | Python `>=3.13`; packaged with `uv`; lockfile committed | M0 | 0001 |
| NFR-02 | Runtime dependencies: stdlib + `pydantic>=2.0` only (no NumPy/SciPy at runtime) | M0 | 0004 |
| NFR-03 | Dev extra may include `pytest`, `pytest-bdd`, `ruff`, `pyright`, `pip-licenses`, `scipy` | M0 / M3 | 0004 |
| NFR-04 | `pyright` `typeCheckingMode = "strict"`; `ruff` lint + format | M0 | — |
| NFR-05 | Apache-2.0; CI fails on GPL/AGPL/LGPL **runtime** dependencies | M0 | 0001 |
| NFR-06 | English for code, docs, ADRs, and CLI strings | M0 | 0001 |
| NFR-07 | Domain models: `frozen=True`, `extra="forbid"`, `schema_version: Literal[1]` | M1 | 0003 |
| NFR-08 | `CaseResult` has no `output` field (zero-leak by construction) | M1 | 0003 |
| NFR-09 | Splits `visible \| holdout \| canary` are disjoint by `case_id`; `is_protected` is orthogonal | M1 | 0003 |
| NFR-10 | Closed `StrEnum`s: `TamperCode`, `ReasonCode`, `WarningCode` | M1 | 0003 |
| NFR-11 | `GateReport` always prints conservative defaults: `alpha=0.05`, `delta_min=0.0` (APPROVE iff `ci_low > 0`), `margin_noninf=0.0`, `min_cases=30`, `max_infra_error_rate=0.0` | M1 | 0005 |
| NFR-12 | CLI exit codes: `0` APPROVE, `10` INCONCLUSIVE, `20` BLOCK, `2` usage/contract/infra; `--strict` `10→20`; `--allow-inconclusive` `10→0` | M1 | 0005 |
| NFR-13 | v0.2 Action treats exit `10` as a non-blocking warning by default | M4 | 0005, 0008 |
| NFR-14 | Deterministic stats: same inputs + `seed=42` ⇒ same CI / p-values | M1 | 0004 |
| NFR-15 | Conventional Commits; TDD; verification-before-completion ([style-guide.md](style-guide.md)) | M0 | — |

## Security controls

| ID | Control | Milestone | ADR |
|---|---|---|---|
| SEC-01 | Fork PR holdout runs only via maintainer trigger on an immutable commit SHA; never `pull_request_target` + untrusted checkout | M4 | 0006, 0008 |
| SEC-02 | Candidate subprocess is isolated: no vault, no LLM secrets, no gate credentials | M3 | 0006, 0007 |
| SEC-03 | All subprocess invocations use `shell=False` | M2 / M3 | 0006, 0007 |
| SEC-04 | Result cache is trust-isolated and keyed by immutable digests | M3 | 0006, 0007 |
| SEC-05 | Third-party GitHub Actions pinned by full commit SHA (version tag in a comment only) | M0 | 0006 |
| SEC-06 | `MarkdownReporter` escapes untrusted text | M1 | 0006 |
| SEC-07 | `gate.toml` paths are checked for traversal / escape from allowed roots | M1 | 0006 |
| SEC-08 | Inspector receives `VaultFingerprints`, not plaintext holdout | M2 | 0006 |
| SEC-09 | `TamperFinding.location` is a PR repo-relative path | M1 | 0003, 0006 |
| SEC-10 | CI `run:` steps do not interpolate untrusted PR/branch metadata in the shell | M0 | 0006 |
| SEC-11 | Milestone security audits are stored **outside** this repository | ongoing | 0006 |
| SEC-12 | Import-mode DeepEval JSON is not a trusted holdout producer | M2 | 0002 |
| SEC-13 | Artifact importers refuse `..` / symlinks, cap JSON/CSV size and nesting, and never echo prompts or documents | v0.4 M2 | 0014 |
| SEC-14 | HTTP MCP binds only `127.0.0.1` / `::1`; `Host` and `Origin` allowlists fail closed; body cap 1 MiB; no `Mcp-Session-Id` | v0.4 M3 | 0015 |
| SEC-15 | Concurrent run workers and HTTP MCP requests cannot overspend the adaptive budget or corrupt SQLite (WAL + `busy_timeout` + RPC lock) | v0.4 M3 | 0015 |

## Conservative policy defaults (NFR-11)

Printed on every `GateReport`, even when overridden:

* `alpha = 0.05`
* `delta_min = 0.0` — APPROVE requires `ci_low > 0`
* `margin_noninf = 0.0`
* `min_cases = 30`
* `max_infra_error_rate = 0.0`

## Unverified items (validate in the named milestone)

Not requirements until measured. Do not invent a pass/fail.

| # | Item | Validate in |
|---|---|---|
| 1 | GitHub Actions secret size limit (48 KB) and Check Run `neutral` conclusion — **verified in M4**; job exit codes are a separate control | M4 |
| 2 | HMAC shingle false-positive rate on standard phrases — **empirically calibrated on a labeled synthetic corpus** ([ADR 0011](decisions/0011-hmac-shingle-fpr-calibration.md)); not a production-corpus guarantee | M2 |
| 3 | PyPI package name claim for `randi` | before v0.1 release |
