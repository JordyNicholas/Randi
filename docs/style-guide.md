# Style guide

How we change this repository. Diátaxis **how-to**.

## Language

English for code, comments, docs, ADRs, commit messages, and CLI strings ([ADR 0001](decisions/0001-positioning-license-and-scope.md)).

## Conventional Commits

Commits use [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<optional scope>): <imperative summary>
```

Types: `feat`, `fix`, `docs`, `test`, `ci`, `refactor`, `perf`, `chore`.

Examples:

* `feat(cli): add randi compare JSONL paths`
* `docs(adr): record bootstrap percentile defaults`
* `test(stats): cross-check McNemar against math.comb`

Do not bundle unrelated refactors with a feature. Do not commit secrets, holdout dumps, or security-audit notes that belong outside the repo ([ADR 0006](decisions/0006-change-inspector-and-security-controls.md)).

## Ruff

Lint and format with the repo config in `pyproject.toml` (`target-version = "py313"`).

```bash
uv run ruff check .
uv run ruff format --check .
```

CI fails if either command fails. Format before you push.

## Pyright strict

`typeCheckingMode = "strict"` on `src/`, `tests/`, and `scripts/`.

```bash
uv run pyright
```

No `Any` in the domain without a documented JSON boundary. Tests are typed. Missing types are errors, not TODOs.

## TDD

For behavior in `src/`:

1. Write a failing test that names the behavior.
2. Run it; confirm it fails for the right reason.
3. Write the minimum code to pass.
4. Run tests; then refactor while staying green.

Configuration-only files (lockfile, workflow YAML, tool config) are exempt. If you wrote production code first, delete it and start from the test.

## Verification-before-completion

Do not claim tests, lint, or types pass without running the commands in the same session and reading the output:

```bash
uv run pytest --cov=src/randi --cov=examples --cov-branch
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pip-licenses
uv run python scripts/check_runtime_licenses.py
```

Coverage configuration lives in `pyproject.toml` (`[tool.coverage.*]`). CI
enforces `--cov-fail-under` (see `.github/workflows/ci.yml`). Optional
mutation testing is documented in [qa.md](qa.md) and is not part of CI.

`scripts/check_runtime_licenses.py` is the Apache-2.0 runtime copyleft gate (GPL/AGPL/LGPL fail). `uv run pip-licenses` lists the whole environment, including dev packages.

## Hexagonal boundaries

* `domain/` does not import `adapters`, `cli`, `application`, `subprocess`, `sqlite3`, Git, DeepEval, or HTTP types.
* Ports are `typing.Protocol`. M3 implements `AppRunner`, `Scorer`, `HoldoutVault`, `ResultCache`. M4 implements `GitHubReporter`. M5 implements `BudgetLedger`. M6 does not add a port ([ADR 0002](decisions/0002-hexagonal-architecture-and-gradual-ports.md), [ADR 0007](decisions/0007-trusted-execution-boundary.md), [ADR 0008](decisions/0008-github-action-fork-policy-and-deepeval-run.md), [ADR 0009](decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md), [ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md)).
* Map vendor DTOs at the adapter boundary ([ADR 0003](decisions/0003-pydantic-domain-contracts-and-zero-leak.md)).

## Citations

Every factual claim in docs needs an open source already verified in the design review, or a new source opened in that change. Never invent metrics, DeepEval fields, or papers. Unverified items stay listed with their status (secret size / `neutral` check — verified in M4; HMAC shingle FPR — synthetic-corpus calibrated, ADR 0011, not a universal guarantee; PyPI name).

## Security hygiene

* Pin GitHub Actions by full commit SHA.
* `subprocess` with `shell=False`.
* No shell interpolation of PR titles, branch names, or fork refs.
* No plaintext holdout in fixtures that ship in the repo; use synthetic visible cases and fingerprints.
