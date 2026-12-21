# QA, coverage, and mutation testing

How-to for running the comprehensive QA suite. English only. Runtime
dependencies stay stdlib + `pydantic>=2.0`; Hypothesis and pytest-cov are
**dev** extras.

## Pytest, coverage, and the CI gate

```bash
uv run pytest
uv run pytest --cov=src/randi --cov=examples --cov-branch
```

CI runs the coverage command with `--cov-fail-under` (see
`.github/workflows/ci.yml`). Local runs omit the fail-under flag so a
laptop can iterate without matching CI's measured baseline.

Hypothesis uses the `ci` profile from `tests/conftest.py`:
`derandomize=True`, `max_examples=50`, no deadline. Set
`HYPOTHESIS_PROFILE=dev` to load the `dev` profile (`max_examples=100`).

Performance methodology, `tracemalloc` caveats, and before/after timings
live in [performance.md](performance.md).

## Property, stateful, stress, and adversarial suites

| Path | What it covers |
|---|---|
| `tests/qa/test_properties.py` | Hypothesis properties for `stats`, fingerprints, models, `evaluate` |
| `tests/qa/test_stateful.py` | `RuleBasedStateMachine` for SQLite budget, holdout vault, Ladder `r_best`, MCP sessions |
| `tests/qa/test_stress_and_failures.py` | Multi-process SQLite, crash/corruption, MCP client failure modes |
| `tests/qa/test_adversarial_and_fuzz.py` | Contamination bypasses, zero-leak CLI audit, JSON-RPC fuzz, size caps |
| `tests/qa/test_cli_and_packaging.py` | Subprocess `--help` / `--version`, usage errors, wheel/sdist `Version` and `Requires-Dist` |

BDD features under `tests/features/` cover the operator lifecycle, persistent
MCP budget, `randi run --max-queries` exhaustion, vault epochs, and zero-dep
artifact importers (`tests/features/artifact_importers.feature`).

## Optional mutation testing (`mutmut`)

`mutmut` is **not** a CI dependency. It is slow, can be flaky on timeout
mutants, and must never be added to `[project.dependencies]` or the GitHub
Actions job. Use it locally when you want to see whether a test would catch
a one-character production change.

Install into a throwaway extra environment (example):

```bash
uv pip install mutmut
uv run mutmut run --paths-to-mutate src/randi/domain/stats.py
uv run mutmut results
```

Keep the mutate path tight (`src/randi/domain/stats.py`,
`src/randi/domain/fingerprints.py`, …). Do not mutate `tests/` or
`examples/`. Treat surviving mutants as a prompt to add a property or unit
test, not as a release blocker.

## Zero-leak and size caps

Errors from CLI and MCP must not include holdout plaintext, HMAC keys, HMAC
digests, or Python tracebacks. JSONL, TOML, diffs, and fingerprint sources
are capped at `MAX_INPUT_BYTES` (8 MiB) via `read_text_limited`. MCP server
frames are capped at 64 KiB; the demo MCP client caps a receive frame at
1 MiB.
