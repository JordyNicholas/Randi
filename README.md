# Randi

**An anti-Goodhart promotion gate for LLM apps.**

Randi is a Python library and CLI that decides whether a change to an LLM app — a prompt, a config, or agent-written code — may be promoted. It is named after [James Randi](https://en.wikipedia.org/wiki/James_Randi): claimed improvements have to be shown under controlled conditions, not on the score the author already optimized.

When the same metric both *guides* a change and *judges* it, the number can move while the task does not (Goodhart). Published cases include an agent that maxed its score by disabling hallucination markers ([arXiv 2505.22954](https://arxiv.org/html/2505.22954v3)), a visible-only gate that was memorized in 7 of 10 seeds ([rsi-loop](https://raw.githubusercontent.com/nickjlamb/rsi-loop/main/README.md)), and LLM judges whose pass rate rose (0.72 → 0.94) while accuracy stayed at 0.20 ([arXiv 2607.05904](https://arxiv.org/abs/2607.05904)). Reusing a holdout adaptively can overfit the holdout itself ([Dwork et al., arXiv 1506.02629](https://arxiv.org/abs/1506.02629)).

Randi asks a narrower question:

> Does this change improve behavior on cases the author did not see, without breaking protected cases, and without signs of tampering?

It answers **APPROVE**, **INCONCLUSIVE**, or **BLOCK**, with paired statistics. It does not replace unit tests, does not propose the next prompt, and does not certify that your metric measures the right thing.

Dupin is a **separate** project. It can consume Randi offline (CLI / JSONL). Randi does not depend on Dupin.

## Status

Pre-alpha. M2 ships `ChangeInspector` (HMAC-SHA256 vault fingerprints + protected paths), DeepEval **import** (no `deepeval` runtime package), `randi fingerprint`, and a synthetic structured-extraction demo with a scripted cheater the gate blocks.

```bash
uv sync --locked
uv run randi --help
uv run randi --version
```

Requires Python 3.13+. Runtime dependencies: the standard library and `pydantic>=2.0` only.

### `randi compare`

Compare two already-produced eval result files. **This command is for local or `visible` runs.** Trusted holdout execution (isolated runner + vault) is v0.2; a JSONL file produced inside a PR is not a trusted holdout path.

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

Exit codes: `0` APPROVE, `10` INCONCLUSIVE, `20` BLOCK, `2` usage/contract/infra. `--strict` maps `10→20`; `--allow-inconclusive` maps `10→0`.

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

## Roadmap

| Release | What ships |
|---|---|
| **v0.1** (M0–M2) | Deterministic pure-Python core, `randi compare`, `ChangeInspector`, `DeepEvalImportAdapter`, synthetic structured-extraction demo (grounding/abstention) and a scripted cheater the gate blocks |
| **v0.2** | Isolated `AppRunner`, `SqliteCache`, `HoldoutVault` with query counter, `DeepEvalAdapter` (`run` mode), thin GitHub Action + fork policy |
| **v0.3+** | Real optimizer loop (DSPy/GEPA) + MCP server with Thresholdout/Ladder query budget |

Details: [docs/roadmap.md](docs/roadmap.md).

## Architecture

Hexagonal layout under `src/randi/`: `domain/`, `ports/`, `adapters/`, `cli/`.

v0.1 implements three ports only — `EvalResultSource`, `ChangeInspector`, `Reporter`. v0.2 ports are documented in [ADR 0002](docs/decisions/0002-hexagonal-architecture-and-gradual-ports.md) and are **not** stubbed here.

More: [docs/architecture.md](docs/architecture.md) · [docs/requirements.md](docs/requirements.md) · [docs/glossary.md](docs/glossary.md) · [docs/style-guide.md](docs/style-guide.md)

## Unverified (do not treat as facts)

These items were **not** verified in the design review. They must be validated in their target milestones — not assumed:

1. GitHub Actions secret size limit, and whether a check can conclude `neutral` (**v0.2**).
2. HMAC shingle false-positive rate on standard phrases — **not empirically calibrated** on a real production corpus (M2 implements keyed shingles; FPR remains unverified).
3. PyPI package name claim for `randi` (**before the v0.1 release**).

## License

[Apache License 2.0](LICENSE). MIT was the simpler permissive alternative; AGPL was rejected for enterprise CI friction ([ADR 0001](docs/decisions/0001-positioning-license-and-scope.md)).
