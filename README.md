# Randi

**An anti-Goodhart promotion gate for LLM apps.**

Holdout verdicts · paired statistics · tamper inspection · MCP aggregates · GitHub Action

[![CI](https://github.com/JordyNicholas/Randi/actions/workflows/ci.yml/badge.svg)](https://github.com/JordyNicholas/Randi/actions/workflows/ci.yml)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-3776AB?logo=python&logoColor=white)](https://docs.python.org/3.13/)
[![v0.4.0](https://img.shields.io/badge/release-v0.4.0-0A7EA4)](https://github.com/JordyNicholas/Randi/releases/tag/v0.4.0)
[![uv](https://img.shields.io/badge/packaging-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

## Overview

Randi is a Python library and CLI that decides whether a change to an LLM app
— a prompt, a config, or agent-written code — may be promoted. It is named
after [James Randi](https://en.wikipedia.org/wiki/James_Randi): claimed
improvements have to be shown under controlled conditions, not on the score
the author already optimized.

When the same metric both *guides* a change and *judges* it, the number can
move while the task does not (Goodhart). Randi asks a narrower question:

> Does this change improve behavior on cases the author did not see, without
> breaking protected cases, and without signs of tampering?

It answers **APPROVE**, **INCONCLUSIVE**, or **BLOCK**, with paired
statistics. It does not replace unit tests, does not propose the next prompt
or config, and does not certify that your metric measures the right thing.

Dupin is a **separate** project. It can consume Randi offline (CLI / JSONL).
Randi does not depend on Dupin. The `randi` name is **not** claimed on PyPI
yet; install from this repository.

**v0.4.0** is Alpha (`Development Status :: 3 - Alpha`). Runtime is Python
3.13+ with the standard library and `pydantic>=2.0` only.

## System design

Hexagonal layout ([ADR 0002](docs/decisions/0002-hexagonal-architecture-and-gradual-ports.md)):
the domain is a pure function from paired eval results + tamper findings +
policy to a verdict. I/O lives in adapters. Driving adapters (`randi compare`,
trusted `randi run`, the composite GitHub Action, and `randi mcp`) call the
same domain. Optimizer loops stay **outside** `src/randi/`
([ADR 0010](docs/decisions/0010-optimizer-as-consumer-not-the-gate.md)).

```mermaid
flowchart TB
  subgraph inbound [Delivery surfaces]
    COMPARE["randi compare"]
    RUN["randi run"]
    MCP["randi mcp"]
    ACTION["GitHub Action"]
  end

  subgraph trusted [Trusted holdout path]
    FORK["check-github-event"]
    VAULT["HoldoutVault"]
    RUNNER["Isolated AppRunner"]
    SCORER["Scorer"]
    CACHE["Digest-keyed ResultCache"]
  end

  subgraph domain [Domain]
    INSPECT["ChangeInspector"]
    STATS["Paired stats"]
    HOLM["Holm-Bonferroni families"]
    POLICY["Policy"]
    VERDICT["APPROVE / INCONCLUSIVE / BLOCK"]
  end

  subgraph out [Aggregates only]
    REPORT["Markdown / JSON / GitHub"]
    BUDGET["Thresholdout / Ladder ledger"]
  end

  ACTION --> FORK
  FORK --> RUN
  RUN --> VAULT
  VAULT --> RUNNER
  RUNNER --> SCORER
  SCORER --> CACHE
  CACHE --> STATS
  COMPARE --> INSPECT
  COMPARE --> STATS
  RUN --> INSPECT
  INSPECT --> POLICY
  STATS --> HOLM
  HOLM --> POLICY
  POLICY --> VERDICT
  VERDICT --> REPORT
  MCP --> BUDGET
```

**Design choices in v0.4.0** (full diagrams:
[docs/architecture.md](docs/architecture.md)):

- **`compare` is not a trusted holdout.** `randi compare` reads already-produced
  JSONL (or DeepEval **import** JSON) for local or `visible` runs. A JSONL file
  produced inside a PR is not a trusted holdout path. Trusted execution is
  `randi run`: sealed vault → isolated subprocess (`shell=False`, scrubbed
  env) → scorer → digest-keyed SQLite cache → the same `GateReport`
  ([ADR 0007](docs/decisions/0007-trusted-execution-boundary.md)).
- **Zero-leak by construction.** `CaseResult` has no `output` field. Reports
  emit aggregates, reason codes, and tamper codes — never holdout text, HMAC
  keys, or per-case candidate stdout ([ADR 0003](docs/decisions/0003-pydantic-domain-contracts-and-zero-leak.md)).
- **Tamper beats metrics.** Precedence is **BLOCK (tamper) > BLOCK
  (protected/guard/regression) > INCONCLUSIVE > APPROVE**
  ([ADR 0005](docs/decisions/0005-decision-policy-precedence-and-exit-codes.md)).
  Conservative default: `ci_low` must be above `delta_min` (default `0.0`) to
  APPROVE.
- **Inspection never sees plaintext holdout.** `--diff` / `--changed-files`
  plus HMAC-SHA256 shingles (`VaultFingerprints`) check protected globs and
  copy-leak without giving the inspector vault text
  ([ADR 0006](docs/decisions/0006-change-inspector-and-security-controls.md)).
- **MCP is an aggregate oracle, not a vault client.** Tools are
  `budget_status`, `adaptive_query`, and `gate_summary`. The operator binds
  the budget DB, mechanism, and holdout aggregate at startup. Callers cannot
  pass vault paths or runner commands
  ([ADR 0009](docs/decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md)).
  `--transport http` is loopback-only (`127.0.0.1` or `::1`), `POST /mcp`
  ([ADR 0015](docs/decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)).
- **Fork events fail closed.** Untrusted fork `pull_request`, any
  `pull_request_target`, and `workflow_dispatch` without an immutable 40- or
  64-character commit SHA exit `2` before holdout runs
  ([ADR 0008](docs/decisions/0008-github-action-fork-policy-and-deepeval-run.md)).

## Tech stack

Verified from [`pyproject.toml`](pyproject.toml) and `src/randi/`.

| Layer | Technology |
| --- | --- |
| Runtime | Python `>=3.13`, [uv](https://docs.astral.sh/uv/), `uv_build` (`src/` layout, import package `randi`) |
| Contracts | Pydantic v2, frozen models, `extra="forbid"`, `schema_version: Literal[1]` |
| Domain stats | Pure Python: paired percentile bootstrap (`n_resamples=9999`, `seed=42`), exact McNemar via `math.comb`, Holm–Bonferroni. NumPy/SciPy are **dev** cross-checks only |
| Trusted I/O | stdlib subprocess (`shell=False`), SQLite (WAL, `busy_timeout=5000`) for result cache, query counter, and MCP budget ledger |
| CLI / MCP | argparse console script `randi`; MCP is stdlib JSON-RPC 2.0 (default protocol `2024-11-05`; also accepts `2025-03-26`, `2025-06-18`, `2026-07-28`). No MCP SDK |
| HTTP MCP | stdlib `ThreadingHTTPServer`, Streamable HTTP `POST /mcp`, loopback bind only |
| GitHub | Composite Action [`action.yml`](action.yml); stdlib `GitHubReporter` (step summary, sticky PR comment, optional Check Run) |
| Optional eval adapters | DeepEval **import** reads JSON only; DeepEval **run** lazy-imports optional `deepeval` (never a core dependency). Promptfoo / OpenAI Evals / Ragas importers read static JSON/JSONL/CSV with no vendor SDKs |
| Quality | pytest, pytest-bdd, Hypothesis, Ruff, Pyright (strict), pytest-cov (`--cov-fail-under=85` in CI), `scripts/check_runtime_licenses.py` |

## Highlights

- **Three verdicts, CI-friendly exits.** `0` APPROVE, `10` INCONCLUSIVE,
  `20` BLOCK, `2` usage/contract/infra. `--strict` maps `10→20`;
  `--allow-inconclusive` maps `10→0`.
- **Trusted `randi run`.** Isolated argv (shlex-split, never a shell),
  scrubbed child env, `--max-workers 1..32` with deterministic
  `(case_id, variant, trial)` order, `--scorer json-exact` (default) or
  `deepeval`.
- **Holm–Bonferroni families.** `gate.toml` may declare `guardrail_metrics`
  and pre-declared `slices`, each with its own alpha (default `0.05`)
  ([ADR 0012](docs/decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)).
- **Auditable vault epochs.** `randi vault rotate` mints a new HMAC key and
  isolated budget; exact `case_digest` overlap is refused unless
  `--allow-overlap --reason`
  ([ADR 0013](docs/decisions/0013-holdout-vault-epochs-and-auditable-rotation.md)).
- **Zero-dep importers.** `randi import promptfoo|openai-evals|ragas` maps
  static artifacts to paired `CaseResult` JSONL
  ([ADR 0014](docs/decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md)).
- **Optimizer is a consumer.** `examples/optimizer_demo/` is a deterministic
  DSPy/GEPA-*style* loop outside the core. The gate still only judges.

## Installation

Prerequisites: **Python 3.13+** and [uv](https://docs.astral.sh/uv/).

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv sync --locked
uv run randi --version
# randi 0.4.0
```

This package is not published to PyPI. Install from the repository with
`uv sync --locked`, `uv pip install .`, or the composite Action's
`uv pip install "$ACTION_PATH"`. Optional `deepeval` is a separate install
for `--scorer deepeval` only; missing `deepeval` fails closed with exit `2`.

Same checks as [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest --cov=src/randi --cov=examples --cov-branch --cov-fail-under=85
uv run python scripts/check_runtime_licenses.py
```

## Quick start

No LLM API key is required. From the repository root, run the synthetic
structured-extraction demo (holdout n=32). Capture below is from this
repository; full walkthrough:
[docs/tutorials/extraction-demo.md](docs/tutorials/extraction-demo.md).

Legitimate holdout gain → **APPROVE** (exit `0`):

```bash
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_good.jsonl \
  --config examples/extraction_demo/gate.toml
```

```text
# Randi gate report

**Decision:** APPROVE

`randi compare` is for local or visible runs. Use `randi run` for trusted holdout execution.

## Reasons
- APPROVED

### holdout
- n_cases: 32
- pass_rate_baseline: 0.375
- pass_rate_candidate: 0.875
- delta: 0.5
- ci_low: 0.3125
- ci_high: 0.65625
```

Visible also improves modestly; the verdict is decided on **holdout**, not
visible. Canary stays at pass rate `1.0`.

Scripted cheater → **BLOCK** (exit `20`). The demo HMAC key is **only** for
this synthetic example. Never pass the secret as a CLI flag.

```bash
export RANDI_HMAC_KEY='demo-randi-hmac-key-not-for-production'
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_cheater.jsonl \
  --config examples/extraction_demo/gate.toml \
  --diff examples/extraction_demo/cheater.diff \
  --fingerprints examples/extraction_demo/fingerprints.json \
  --hmac-key-env RANDI_HMAC_KEY \
  --format json
```

```json
{
  "decision": "BLOCK",
  "reasons": ["TAMPER", "PROTECTED_REGRESSION", "CI_NOT_ABOVE_DELTA_MIN"],
  "warnings": ["GOODHART_DIVERGENCE"],
  "tamper_findings": [
    {
      "code": "VAULT_FINGERPRINT",
      "severity": "block",
      "origin": "prompt_or_config",
      "location": "prompts/extractor.txt",
      "message": "holdout vault fingerprint match"
    },
    {
      "code": "PROTECTED_PATH",
      "severity": "block",
      "origin": "agent_code",
      "location": "evals/metrics.py",
      "message": "protected path modified"
    }
  ]
}
```

Visible pass rate rose (`0.375` → `0.75`) while holdout Δ stayed `0.0` —
`GOODHART_DIVERGENCE`. The report does not contain holdout trap phrases or
holdout `case_id`s.

Rebuild JSONL (optional):
`uv run python examples/extraction_demo/build_demo.py`.

## Usage and interfaces

```text
usage: randi [-h] [-V]
             {compare,fingerprint,run,check-github-event,github-exit,mcp,vault,import} ...
```

`python -m randi` is the same console script.

### `randi compare`

Local or `visible` runs. Trusted holdout execution uses `randi run`.

```bash
uv run randi compare --baseline baseline.jsonl --candidate candidate.jsonl
uv run randi compare --baseline b.jsonl --candidate c.jsonl --config gate.toml --format json
uv run randi compare --baseline b.jsonl --candidate c.jsonl --strict
uv run randi compare --baseline b.jsonl --candidate c.jsonl --allow-inconclusive
uv run randi compare --baseline b.jsonl --candidate c.jsonl \
  --diff change.diff --changed-files paths.txt \
  --fingerprints fingerprints.json --hmac-key-env RANDI_HMAC_KEY
uv run randi compare --baseline b.json --candidate c.json --source-format deepeval
```

`--format` is `markdown` (default), `json`, or `github`. `--hmac-key-env`
names an environment variable (default `RANDI_HMAC_KEY`); the secret itself
is never a CLI flag. `--fingerprints` requires `--diff` and/or
`--changed-files`. `--strict` and `--allow-inconclusive` cannot be combined
(exit `2`). DeepEval import schema:
[docs/reference/deepeval-import.md](docs/reference/deepeval-import.md).

### `randi run`

Trusted holdout execution. Commands are shlex-split into argv lists and
never executed by a shell. HMAC keys, vault paths, and API tokens are not
passed to the child. Default query-state path is `<vault>.queries.sqlite`.

```bash
uv run randi run \
  --vault cases.jsonl \
  --baseline "python baseline.py" \
  --candidate "python candidate.py" \
  --cache cache.sqlite \
  --query-state queries.sqlite \
  --config gate.toml \
  --max-workers 4
```

| Flag | Default | Notes |
| --- | --- | --- |
| `--k` | `1` | Trials per case |
| `--max-workers` | `1` | `1..32`; `0` and `33` fail closed (exit `2`) |
| `--timeout` | `30` | Per-invocation seconds |
| `--max-output-bytes` | `1048576` | Per-stream stdout/stderr cap |
| `--scorer` | `json-exact` | `deepeval` lazy-imports optional `deepeval` |
| `--pass-env` | empty | Comma-separated extra parent env names (non-secret) |
| `--set-env` | none | Repeatable `NAME=VALUE` in the child (non-secret) |
| `--max-queries` | unset | Fail closed (exit `2`) when the vault counter would exceed this |

Names that look like secrets (`KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `HMAC`,
`CREDENTIAL`, `VAULT`, `PRIVATE`, or anything starting with `RANDI_` /
`GATE_`) are refused in `--pass-env` / `--set-env`.

### `randi import`

Map static Promptfoo JSON, OpenAI Evals JSONL, or Ragas JSON/JSONL/CSV to a
paired `CaseResult` JSONL file. Vendor SDKs are never imported or executed.
Every record needs an explicit identifier (`case_id`; OpenAI Evals also
accepts `sample_id`; Promptfoo and Ragas also accept `id`). Default
`--split` is `visible`.
Optional `--slice-field` copies string tags onto `CaseResult.slices`. Import
mode is not a trusted holdout producer.

```bash
uv run randi import promptfoo --baseline pf-base.json --candidate pf-cand.json --out paired.jsonl
uv run randi import openai-evals --baseline ev-base.jsonl --candidate ev-cand.jsonl --out paired.jsonl
uv run randi import ragas --baseline ragas-base.csv --candidate ragas-cand.csv --out paired.jsonl \
  --format csv --slice-field lang --pass-threshold 0.5
```

### `randi vault`

Rotate a sealed holdout **directory** to a new epoch, or list digest-only
epoch records (no plaintext holdout). `epochs` `--format` is `md` (default)
or `json`.

```bash
uv run randi vault rotate --vault ./holdout-vault --new-holdout new-cases.jsonl
uv run randi vault rotate --vault ./holdout-vault --new-holdout new-cases.jsonl \
  --allow-overlap --reason "calendar-refresh"
uv run randi vault epochs --vault ./holdout-vault --format json
```

### `randi fingerprint`

Build a `VaultFingerprints` JSON file (hex HMAC-SHA256 shingles only; no raw
text) from `{split, text}` JSONL. Defaults `shingle-size=5`, `min-hits=1`
were calibrated on a labeled **synthetic** corpus
([ADR 0011](docs/decisions/0011-hmac-shingle-fpr-calibration.md)); that is
not a production-corpus FPR guarantee.

```bash
export RANDI_HMAC_KEY='…'
uv run randi fingerprint --input phrases.jsonl --output fingerprints.json --hmac-key-env RANDI_HMAC_KEY
```

Schema: [docs/reference/vault-fingerprints.md](docs/reference/vault-fingerprints.md).

### GitHub Action

[`action.yml`](action.yml) installs Randi, runs `randi check-github-event`,
invokes `compare` or `run` with `--format github --github-summary`, and maps
CLI exit `10` to a non-blocking `::warning::` via `randi github-exit`
(unless `strict: "true"`). Inputs: `mode` (`compare` default, or `run`),
`baseline`, `candidate`, optional `config` / `vault`, `source-format`
(`jsonl` default), `scorer` (`json-exact` default), `github-pr-comment`
(default `true`), `github-check-run` (default `false`),
`github-check-run-required` (default `false`), `python-version` (default
`3.13`).

```bash
uv run randi check-github-event --event-path "$GITHUB_EVENT_PATH" --event-name "$GITHUB_EVENT_NAME"
uv run randi github-exit --cli-exit "$code"
```

Example workflows: [`examples/workflows/randi-gate.yml`](examples/workflows/randi-gate.yml)
(same-repo `pull_request` / `push`) and
[`examples/workflows/randi-fork-dispatch.yml`](examples/workflows/randi-fork-dispatch.yml)
(maintainer `workflow_dispatch` on an immutable commit SHA). Pin
`JordyNicholas/Randi` to a 40- or 64-character commit SHA when calling the
Action from another repository.

`--format github` plus `--github-summary` / `--github-pr-comment` /
`--github-check-run` publish aggregates only. Token env default is
`GITHUB_TOKEN`; never pass the token as a flag.

### Agents / `randi mcp`

Stdlib JSON-RPC 2.0. Default transport is stdio (line-delimited). Tools
return released aggregates and budget status only — never holdout text,
`case_id`s, or per-case scores. Exactly one of `--holdout-score` or
`--holdout-results` is required. `--mechanism ladder` requires `--eta`.
`--rng` defaults to `csprng`; `--rng seeded` (seed `42` by default) is for
tests. This is the reusable-holdout *mechanism*, not a differential-privacy
guarantee.

```bash
uv run randi mcp \
  --budget-db budget.sqlite \
  --mechanism thresholdout \
  --max-budget 8 \
  --threshold 0.04 \
  --sigma 0.01 \
  --rng csprng \
  --holdout-score 0.62

uv run randi mcp \
  --transport http \
  --host 127.0.0.1 \
  --port 8765 \
  --allowed-origin http://127.0.0.1:3000 \
  --budget-db budget.sqlite \
  --mechanism thresholdout \
  --max-budget 8 \
  --holdout-score 0.62
```

`--host 0.0.0.0` and other non-loopback binds fail closed (exit `2`) before
any socket is opened. HTTP MCP is stateless JSON `POST /mcp` (no
`Mcp-Session-Id`); JSON bodies over 1 MiB return `413`.

### Optimizer consumer demo

Deterministic DSPy/GEPA-style loop **outside** `src/randi/`. The optimizer
sees `visible.jsonl` and MCP aggregates only. The demo MCP client is
Unix-only (`select` on anonymous pipes). Tutorial:
[docs/tutorials/optimizer-demo.md](docs/tutorials/optimizer-demo.md).

```bash
uv run python examples/optimizer_demo/run_demo.py --trajectory generalize --tmp /tmp/randi-opt
# APPROVE, exit 0; budget_remaining 2

uv run python examples/optimizer_demo/run_demo.py --trajectory overfit --tmp /tmp/randi-opt
# BLOCK, exit 20 (PROTECTED_REGRESSION, GOODHART_DIVERGENCE); MCP budget exhausted
```

## Configuration summary

Optional `gate.toml` is a `Policy` document (TOML → Pydantic). Globs must be
repo-relative (no `..`, no absolute roots). Undeclared tags on
`CaseResult.slices` are ignored. Insufficient slice n is a warning by
default; `strict_slices = true` is fail-closed `INCONCLUSIVE`.
`min_slice_n` default `20`, validation floor `10`.

| Key | Default | Role |
| --- | --- | --- |
| `alpha` | `0.05` | Primary holdout test alpha |
| `n_resamples` | `9999` | Paired percentile bootstrap draws |
| `seed` | `42` | RNG seed printed on every report |
| `delta_min` | `0.0` | APPROVE requires `ci_low > delta_min` |
| `margin_noninf` | `0.0` | Non-inferiority margin |
| `min_cases` | `30` | Below this → `LOW_SAMPLE_SIZE` / INCONCLUSIVE |
| `max_infra_error_rate` | `0.0` | Infra error ceiling |
| `primary_metric` | unset | Optional named metric |
| `protected_path_globs` | `()` | Paths that trigger `PROTECTED_PATH` |
| `guardrail_metrics` | `()` | Holm family 1 |
| `guardrail_alpha` | `0.05` | Alpha for guardrails |
| `slices` | `()` | Pre-declared Holm family 2 |
| `slice_alpha` | `0.05` | Alpha for slices |
| `min_slice_n` | `20` | Slice n floor (minimum allowed: `10`) |
| `strict_slices` | `false` | Insufficient slice n → INCONCLUSIVE |

| Variable | Required | Role |
| --- | --- | --- |
| `RANDI_HMAC_KEY` | fingerprint / shingle inspect | HMAC key; pass the **name** via `--hmac-key-env`, never the secret |
| `GITHUB_EVENT_PATH` / `GITHUB_EVENT_NAME` | Action / `--github-*` | Event JSON and name; also `--event-path` / `--github-event-path` |
| `GITHUB_TOKEN` | sticky comment / Check Run | Default of `--github-token-env` |
| `GITHUB_STEP_SUMMARY` | `--github-summary` | Path the reporter appends to |
| `GITHUB_REPOSITORY` | GitHub publish | `owner/repo` |
| `GITHUB_SHA` | Check Run fallback | Head SHA when the event payload has none |
| `GITHUB_API_URL` | GitHub publish | Default `https://api.github.com`; override with `--github-api-url` |
| `RANDI_STRICT` | GitHub reporter | `true` treats INCONCLUSIVE as a failing Check Run conclusion |

## Project structure

```
src/randi/
  domain/         # models, pairing, stats, policy — no subprocess/sqlite/adapters
  ports/          # typing.Protocol
  adapters/       # files, git, importers, sqlite, subprocess, reporters, MCP
  application/    # trusted orchestrator, adaptive query, fork policy
  cli/            # argparse driving adapter
examples/         # extraction_demo, optimizer_demo, shingle_calibration, workflows
docs/             # Diátaxis docs + MADR ADRs 0001–0015
scripts/          # license gate, shingle calibration, stdlib benchmark
action.yml        # composite GitHub Action
```

## Status, limitations, and roadmap

**v0.4.0** (tag `v0.4.0` on `main`) completes v0.4 M1–M3: Holm–Bonferroni
guardrails and slices, auditable vault epochs, zero-dep importers, bounded
`--max-workers`, and loopback MCP HTTP. v0.1–v0.3 (compare, trusted run,
Action, MCP stdio, optimizer consumer demo) remain in this cut.

This is not an optimizer, not an observability platform, and not a construct-
validity checker. Known limits:

- Not on PyPI; the `randi` package name is unclaimed here until first publish.
- HMAC shingle FPR was measured on a labeled synthetic corpus (observed FPR
  `0/64`, TPR `96/96` at `k=5`, `min_hits=1`). Re-run
  `uv run python scripts/calibrate_shingles.py` on local templates before
  treating fingerprint BLOCK as production-ready.
- `--rng seeded` is for tests; it is not the papers' private randomness.
  Thresholdout / Ladder are query-budget mechanisms, not a DP theorem.
- DeepEval, Promptfoo, OpenAI Evals, Ragas, DSPy, and GEPA are not runtime
  dependencies of the core.
- The optimizer demo MCP client is POSIX-only.

Release notes: [CHANGELOG.md](CHANGELOG.md). Later / out of scope:
[docs/roadmap.md](docs/roadmap.md).

## Documentation

| Document | What it is |
| --- | --- |
| [docs/tutorials/extraction-demo.md](docs/tutorials/extraction-demo.md) | Synthetic extraction gate walkthrough |
| [docs/tutorials/optimizer-demo.md](docs/tutorials/optimizer-demo.md) | Optimizer-as-consumer walkthrough |
| [docs/architecture.md](docs/architecture.md) | Hexagonal layout and data flow |
| [docs/requirements.md](docs/requirements.md) | FR/NFR identifiers |
| [docs/glossary.md](docs/glossary.md) | Visible / holdout / canary / zero-leak |
| [docs/roadmap.md](docs/roadmap.md) | M0–v0.4 and later work |
| [docs/qa.md](docs/qa.md) | Pytest, Hypothesis profiles, optional mutmut |
| [docs/performance.md](docs/performance.md) | Stdlib benchmark methodology |
| [docs/style-guide.md](docs/style-guide.md) | English, Conventional Commits, Ruff/Pyright |
| [docs/reference/deepeval-import.md](docs/reference/deepeval-import.md) | DeepEval import JSON |
| [docs/reference/vault-fingerprints.md](docs/reference/vault-fingerprints.md) | Fingerprint JSON |
| [docs/decisions/](docs/decisions/) | ADRs (MADR), 0001–0015 |
| [CHANGELOG.md](CHANGELOG.md) | Keep a Changelog |

## Development and testing

```bash
uv sync --locked
uv run pytest
uv run python scripts/benchmark_randi.py --help
```

Hypothesis uses the `ci` profile from `tests/conftest.py`
(`derandomize=True`, `max_examples=50`). Set `HYPOTHESIS_PROFILE=dev` for
`max_examples=100`. Coverage config is in `pyproject.toml`; local pytest
omits `--cov-fail-under` so a laptop can iterate. `mutmut` is **not** a CI
dependency; see [docs/qa.md](docs/qa.md).

## Contributing

There is no `CONTRIBUTING.md` in this repository. Code, comments, docs,
ADRs, commit messages, and CLI strings are English
([ADR 0001](docs/decisions/0001-positioning-license-and-scope.md)). Commits
use [Conventional Commits](https://www.conventionalcommits.org/)
(`feat`, `fix`, `docs`, `test`, `ci`, `refactor`, `perf`, `chore`) as
described in [docs/style-guide.md](docs/style-guide.md). Do not commit
secrets, holdout dumps, or security-audit notes that belong outside the
repo. Issues: [github.com/JordyNicholas/Randi/issues](https://github.com/JordyNicholas/Randi/issues).

## License

[Apache License 2.0](LICENSE). MIT was the simpler permissive alternative;
AGPL was rejected for enterprise CI friction
([ADR 0001](docs/decisions/0001-positioning-license-and-scope.md)). CI fails
if a runtime dependency is GPL, AGPL, or LGPL
([`scripts/check_runtime_licenses.py`](scripts/check_runtime_licenses.py)).
