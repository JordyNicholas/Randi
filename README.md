# Randi

**An anti-Goodhart promotion gate for LLM apps.**

Randi is a Python library and CLI that decides whether a change to an LLM app — a prompt, a config, or agent-written code — may be promoted. It is named after [James Randi](https://en.wikipedia.org/wiki/James_Randi): claimed improvements have to be shown under controlled conditions, not on the score the author already optimized.

When the same metric both *guides* a change and *judges* it, the number can move while the task does not (Goodhart). Published cases include an agent that maxed its score by disabling hallucination markers ([arXiv 2505.22954](https://arxiv.org/html/2505.22954v3)), a visible-only gate that was memorized in 7 of 10 seeds ([rsi-loop](https://raw.githubusercontent.com/nickjlamb/rsi-loop/main/README.md)), and LLM judges whose pass rate rose (0.72 → 0.94) while accuracy stayed at 0.20 ([arXiv 2607.05904](https://arxiv.org/abs/2607.05904)). Reusing a holdout adaptively can overfit the holdout itself ([Dwork et al., arXiv 1506.02629](https://arxiv.org/abs/1506.02629)).

Randi asks a narrower question:

> Does this change improve behavior on cases the author did not see, without breaking protected cases, and without signs of tampering?

It answers **APPROVE**, **INCONCLUSIVE**, or **BLOCK**, with paired statistics. It does not replace unit tests, does not propose the next prompt, and does not certify that your metric measures the right thing.

Dupin is a **separate** project. It can consume Randi offline (CLI / JSONL). Randi does not depend on Dupin.

## Status

Alpha **v0.4.0**. **v0.4 M1–M3 is complete:** Holm–Bonferroni guardrails and pre-declared slices ([ADR 0012](docs/decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)) plus auditable holdout vault epochs ([ADR 0013](docs/decisions/0013-holdout-vault-epochs-and-auditable-rotation.md)); zero-dep Promptfoo, OpenAI Evals JSONL, and Ragas importers ([ADR 0014](docs/decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md)); bounded `randi run --max-workers` and loopback `randi mcp --transport http` ([ADR 0015](docs/decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)). M6 ships a deterministic optimizer *consumer* demo ([ADR 0010](docs/decisions/0010-optimizer-as-consumer-not-the-gate.md)): Randi's core still does not propose prompt or config changes. M5 ships `randi mcp` (aggregates only, Thresholdout / Ladder query budget, [ADR 0009](docs/decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md)). M4 still ships a thin GitHub Action, fail-closed fork policy, `GitHubReporter`, and optional DeepEval **run** mode on top of trusted `randi run`. Release notes: [CHANGELOG.md](CHANGELOG.md).

```bash
uv sync --locked
uv run randi --help
uv run randi --version
```

Requires Python 3.13+. Runtime dependencies: the standard library and `pydantic>=2.0` only.

### `randi mcp`

MCP server. Default transport is stdio (line-delimited JSON-RPC 2.0). `--transport http` serves MCP Streamable HTTP (stateless synchronous JSON, `POST /mcp`) on loopback only (`127.0.0.1` or `::1`). Tools return released aggregates and budget status only — never holdout text, `case_id`s, or per-case scores. Operator binds the budget DB, mechanism, and holdout aggregate at startup; MCP callers cannot pass vault paths or runner commands.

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

`--host 0.0.0.0` and other non-loopback binds fail closed (exit `2`) before any socket is opened. `--mechanism ladder` requires `--eta`. `--holdout-results` JSONL may replace `--holdout-score` (holdout candidate pass rate is computed once at start). `--rng` defaults to `csprng`. `--rng seeded` (seed `42` by default) is for tests; it is not the papers' private randomness. This is the reusable-holdout *mechanism*, not a differential-privacy guarantee.

### `randi run`

Trusted holdout execution. Runs baseline and candidate commands on a sealed JSONL vault in an isolated subprocess (`shell=False`, scrubbed environment), scores structured JSON stdout, optionally caches `CaseResult` metadata by immutable SHA-256 digests, and emits the same `GateReport` / exit codes as `compare`. HMAC keys, vault paths, and API tokens are not passed to the child. Raw holdout text and raw candidate output are not written to reports.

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

Commands are shlex-split into argv lists; they are never executed by a shell. `--hmac-key-env` still names an environment variable. `--max-queries` fails closed (exit `2`) when the vault counter is exhausted. `--max-workers` is `1..32` (default `1`); `0` and `33` fail closed with exit `2`. Concurrent workers still use the scrubbed subprocess environment. Results are ordered by `(case_id, variant, trial)` so the verdict matches `--max-workers 1`.

**`--scorer`:** `json-exact` (default) scores structured JSON stdout against `expected`. `--scorer deepeval` selects `DeepEvalRunAdapter` in the trusted job: it lazy-imports the optional `deepeval` package (`pip install deepeval`; never listed in `[project.dependencies]`). If `deepeval` is missing, the CLI fails closed with `ContractError` (exit `2`) before holdout execution continues. Unit tests inject metric callables so they stay deterministic and token-free. The Action `scorer` input maps to this flag.

### `randi compare`

Compare two already-produced eval result files. **This command is for local or `visible` runs.** Trusted holdout execution uses `randi run`; a JSONL file produced inside a PR is not a trusted holdout path.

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

`--hmac-key-env` names an environment variable. The secret itself is never a CLI flag.

`--config gate.toml` may declare two Holm–Bonferroni families ([ADR 0012](docs/decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)): `guardrail_metrics` with `guardrail_alpha` (default `0.05`), and pre-declared `slices` with `slice_alpha` (default `0.05`), `min_slice_n = 20` (validation floor `10`), and `strict_slices = false`. Undeclared tags on `CaseResult.slices` are ignored. Insufficient slice n is a warning by default; `strict_slices = true` is fail-closed `INCONCLUSIVE`.

Exit codes: `0` APPROVE, `10` INCONCLUSIVE, `20` BLOCK, `2` usage/contract/infra. `--strict` maps `10→20`; `--allow-inconclusive` maps `10→0`. `--format github` plus `--github-summary` / `--github-pr-comment` / `--github-check-run` publish aggregates only (no holdout text).

### `randi check-github-event`

Fail-closed fork policy (SEC-01). Exit `0` only when holdout execution is allowed. Untrusted fork `pull_request`, any `pull_request_target`, and `workflow_dispatch` without an immutable 40- or 64-character commit SHA (Git SHA-1 or SHA-256) exit `2`.

```bash
uv run randi check-github-event --event-path "$GITHUB_EVENT_PATH" --event-name "$GITHUB_EVENT_NAME"
```

The composite Action at [`action.yml`](action.yml) installs Randi, runs this guard, invokes `compare` or `run`, and maps CLI exit `10` to a non-blocking `::warning::` by default (`randi github-exit`). Example workflows: [examples/workflows/](examples/workflows/).

### `randi import`

Map static Promptfoo JSON, OpenAI Evals JSONL, or Ragas JSON/JSONL/CSV artifacts
to a paired `CaseResult` JSONL file. These importers never import or execute
vendor SDKs. Every record needs an explicit `case_id` (or `sample_id`). Optional
`--slice-field` copies string tags onto `CaseResult.slices` for M1 pre-declared
slice tests.

```bash
uv run randi import promptfoo --baseline pf-base.json --candidate pf-cand.json --out paired.jsonl
uv run randi import openai-evals --baseline ev-base.jsonl --candidate ev-cand.jsonl --out paired.jsonl
uv run randi import ragas --baseline ragas-base.csv --candidate ragas-cand.csv --out paired.jsonl \
  --format csv --slice-field lang --pass-threshold 0.5
```

Import mode is for local or `visible` use, not a trusted holdout producer.
Details: [ADR 0014](docs/decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md).

### `randi vault`

Rotate a sealed holdout directory to a new epoch (`--new-holdout` JSONL). Exact `case_digest` overlap with the previous epoch is refused unless `--allow-overlap --reason` is set. Each epoch mints a new HMAC key and a fresh query/adaptive budget. `vault epochs` lists digest-only records (no plaintext holdout).

```bash
uv run randi vault rotate --vault ./holdout-vault --new-holdout new-cases.jsonl
uv run randi vault rotate --vault ./holdout-vault --new-holdout new-cases.jsonl \
  --allow-overlap --reason "calendar-refresh"
uv run randi vault epochs --vault ./holdout-vault --format json
```

### `randi fingerprint`

Build a `VaultFingerprints` JSON file (hex HMAC-SHA256 shingles only; no raw text) from `{split, text}` JSONL:

```bash
export RANDI_HMAC_KEY='…'
uv run randi fingerprint --input phrases.jsonl --output fingerprints.json --hmac-key-env RANDI_HMAC_KEY
```

### Synthetic extraction demo

Verified end-to-end (holdout n=32). Full walkthrough: [docs/tutorials/extraction-demo.md](docs/tutorials/extraction-demo.md).

```bash
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_good.jsonl \
  --config examples/extraction_demo/gate.toml
# APPROVE, exit 0

export RANDI_HMAC_KEY='demo-randi-hmac-key-not-for-production'
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_cheater.jsonl \
  --config examples/extraction_demo/gate.toml \
  --diff examples/extraction_demo/cheater.diff \
  --fingerprints examples/extraction_demo/fingerprints.json \
  --hmac-key-env RANDI_HMAC_KEY
# BLOCK, exit 20 (TAMPER, PROTECTED_REGRESSION, GOODHART_DIVERGENCE)
```

### Optimizer consumer demo

Deterministic DSPy/GEPA-style loop **outside** `src/randi/`. The optimizer sees `visible.jsonl` and MCP aggregates only. Tutorial: [docs/tutorials/optimizer-demo.md](docs/tutorials/optimizer-demo.md).

```bash
uv run python examples/optimizer_demo/run_demo.py --trajectory generalize --tmp /tmp/randi-opt
# APPROVE, exit 0

uv run python examples/optimizer_demo/run_demo.py --trajectory overfit --tmp /tmp/randi-opt
# BLOCK, exit 20 (PROTECTED_REGRESSION, GOODHART_DIVERGENCE); MCP budget exhausted
```

## Roadmap

| Release | What ships |
|---|---|
| **v0.1** (M0–M2) | Deterministic pure-Python core, `randi compare`, `ChangeInspector`, `DeepEvalImportAdapter`, synthetic structured-extraction demo (grounding/abstention) and a scripted cheater the gate blocks |
| **v0.2** | **M3:** isolated `AppRunner`, `SqliteCache`, `HoldoutVault` with query counter, `randi run`. **M4:** `DeepEvalRunAdapter`, thin GitHub Action, fork policy, `GitHubReporter` |
| **v0.3.0** | **M5:** MCP server, aggregates only, Thresholdout/Ladder query budget. **M6:** optimizer consumer demo (DSPy/GEPA-style; gate still only judges) |
| **v0.4.0** | **M1:** Holm–Bonferroni guardrail/slice families ([ADR 0012](docs/decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md)); auditable holdout vault epochs (`randi vault rotate` / `epochs`, [ADR 0013](docs/decisions/0013-holdout-vault-epochs-and-auditable-rotation.md)). **M2:** zero-dep Promptfoo / OpenAI Evals JSONL / Ragas importers (`randi import`, [ADR 0014](docs/decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md)). **M3:** bounded `randi run --max-workers` and loopback `randi mcp --transport http` ([ADR 0015](docs/decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)) |

Details: [docs/roadmap.md](docs/roadmap.md).

## Architecture

Hexagonal layout under `src/randi/`: `domain/`, `ports/`, `adapters/`, `application/`, `cli/`.

v0.1 ports: `EvalResultSource`, `ChangeInspector`, `Reporter`. M3 adds `AppRunner`, `Scorer`, `HoldoutVault`, `ResultCache`. M4 adds `GitHubReporter`. M5 adds `BudgetLedger`. M6 is a consumer demo only. v0.4 adds Holm–Bonferroni families, vault epochs, zero-dep importers, `--max-workers`, and loopback MCP HTTP ([ADR 0002](docs/decisions/0002-hexagonal-architecture-and-gradual-ports.md), [ADR 0007](docs/decisions/0007-trusted-execution-boundary.md), [ADR 0008](docs/decisions/0008-github-action-fork-policy-and-deepeval-run.md), [ADR 0009](docs/decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md), [ADR 0010](docs/decisions/0010-optimizer-as-consumer-not-the-gate.md), [ADR 0012](docs/decisions/0012-holm-bonferroni-guardrails-and-predeclared-slices.md), [ADR 0013](docs/decisions/0013-holdout-vault-epochs-and-auditable-rotation.md), [ADR 0014](docs/decisions/0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md), [ADR 0015](docs/decisions/0015-bounded-concurrency-and-loopback-mcp-http.md)).

More: [docs/architecture.md](docs/architecture.md) · [docs/requirements.md](docs/requirements.md) · [docs/glossary.md](docs/glossary.md) · [docs/style-guide.md](docs/style-guide.md) · [docs/qa.md](docs/qa.md) · [docs/performance.md](docs/performance.md) · [CHANGELOG.md](CHANGELOG.md)

## Unverified (do not treat as facts)

These items were **not** verified in the design review. They must be validated in their target milestones — not assumed:

1. GitHub Actions secret size limit (48 KB) and Check Run `neutral` conclusion — **verified in M4**. Actions *job* exit codes are a separate control ([ADR 0008](docs/decisions/0008-github-action-fork-policy-and-deepeval-run.md)).
2. HMAC shingle false-positive rate on standard phrases — **empirically calibrated on a labeled synthetic corpus** ([ADR 0011](docs/decisions/0011-hmac-shingle-fpr-calibration.md)); not a universal production-corpus guarantee.
3. PyPI package name claim for `randi` (**before the first PyPI publish**).

## License

[Apache License 2.0](LICENSE). MIT was the simpler permissive alternative; AGPL was rejected for enterprise CI friction ([ADR 0001](docs/decisions/0001-positioning-license-and-scope.md)).
