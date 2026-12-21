---
status: accepted
date: 2026-12-21
deciders: Jordy Nicholas
---

# Zero-dependency artifact importers (Promptfoo, OpenAI Evals JSONL, Ragas)

## Context and Problem Statement

Teams already run Promptfoo, OpenAI Evals, or Ragas and want Randi to judge those
results. Pulling those frameworks in as runtime dependencies would add SDKs,
optional LLM clients, and (for Ragas) pandas-shaped stacks — violating NFR-02
(stdlib + `pydantic>=2.0`) and expanding the supply-chain and execution surface
of a promotion gate that must never run untrusted eval code.

How do we ingest Promptfoo, OpenAI Evals, and Ragas results so they become
`CaseResult` JSONL for `randi compare` / `PairedDataset` without new runtime
dependencies, without executing vendor code, and without leaking prompts or
documents?

## Decision Drivers

* NFR-02: runtime stays Python `>=3.13` stdlib + `pydantic>=2.0`. No
  `promptfoo`, `evals`, `ragas`, or `pandas` imports.
* Zero-leak (ADR 0003): errors, logs, and imported JSONL never contain prompts,
  documents, expected outputs, or candidate text.
* Stable pairing: explicit `case_id` only. Positional / index pairing is a
  contract error (same rule as DeepEval import, ADR 0003).
* Import mode is not a trusted holdout producer (SEC-12). Operators still use
  `randi run` for sealed execution.
* DoS: bounded reads, JSON nesting, JSONL/CSV line and cell caps; Python 3.13
  `sys.set_int_max_str_digits` (`ValueError` on >4300-digit integers) and
  `RecursionError` map to content-free `ContractError`.
* Paths go through `domain/paths.py`. Artifact I/O refuses `..` and does not
  follow input/output symlinks (`O_NOFOLLOW`), closing symlink TOCTOU.
* Backward compatibility: `schema_version=1`, `frozen=True`, `extra="forbid"`.
  Importers emit existing `CaseResult` rows; `PairedDataset` is unchanged.

## Considered Options

* Zero-dep static JSON/JSONL/CSV artifact importers behind `randi import`
* Optional extra dependencies that import each vendor SDK
* Shell out to `npx promptfoo` / `ragas` CLIs and parse stdout

## Decision Outcome

Chosen option: **"Zero-dep static artifact importers"**.

`randi import promptfoo`, `randi import openai-evals`, and `randi import ragas`
read already-serialized artifacts, map them at the adapter boundary, and write
a paired `CaseResult` JSONL file. Shared helpers live in
`adapters/artifact_import.py`. No vendor package is imported or executed.

### Commands

```text
randi import promptfoo --baseline <path> --candidate <path> --out <jsonl>
    [--split holdout|visible|canary] [--slice-field <key>]
randi import openai-evals --baseline <path> --candidate <path> --out <jsonl>
    [--split holdout|visible|canary] [--slice-field <key>]
randi import ragas --baseline <path> --candidate <path> --out <jsonl>
    [--format json|jsonl|csv] [--split holdout|visible|canary]
    [--slice-field <key>] [--pass-threshold <float>]
```

`--split` defaults to `visible`. `--out` is one JSONL stream containing both
variants. That file loads with `JsonlSource` and `PairedDataset` without
modification. `randi compare` still takes two files; split the JSONL by
`variant` or call `evaluate()` on the combined rows.

### Explicit `case_id`

Pairing is never by list order or row index. Every record must carry a
non-empty, stripped, non-positional identifier:

| Importer | Accepted fields (first match) |
|---|---|
| Promptfoo | `testCase.metadata.case_id`, `testCase.vars.case_id`, `testCase.id`, `id` |
| OpenAI Evals | `sample_id`, `case_id` (event or `data`) |
| Ragas | `case_id`, `id` (JSON field or CSV column) |

Missing, blank, or DeepEval-style positional ids (`test_case_0`,
`conversational_test_case_12`) raise `ContractError`. Duplicate `case_id`
within a variant is rejected. Baseline and candidate must have the same
`case_id` set; `split` and `slices` must match per id.

Integer fields such as Promptfoo `testIdx` are **not** used as identifiers.

### Artifact schemas

**Promptfoo.** JSON object with `results.results` or `outputs` (or a top-level
array). Maps `success` / `pass` (boolean) or finite `score >= 0.5`;
`latencyMs` → `latency_ms`; `cost` → `cost_usd`; `tokenUsage.prompt` /
`completion` (also under `response`) → `tokens_in` / `tokens_out`. Optional
`score` / `namedScores` become `MetricResult`s. Prompts and responses are
dropped.

**OpenAI Evals.** JSONL event log. Lines with `type` `spec`, `final_report`, or
`sampling` are skipped. One `match` event and one `metrics` event with the
same `sample_id` merge into one row. A second `match`, a second `metrics`,
or conflicting `--slice-field` values for the same id fail closed. Pass
comes from `correct` / `passed` / `match` booleans, else finite `accuracy` /
`score >= 0.5`. Expected, picked, and sampled strings are dropped.

**Ragas.** JSON (list, or `{scores|dataset|results: [...]}`), JSONL, or
stdlib `csv`. `--format` is inferred from `.json` / `.jsonl` / `.csv` when
omitted. Explicit boolean `passed` wins. Otherwise known metric columns
(`faithfulness`, `answer_relevancy`, …) plus other numeric identifier columns
must all be `>= --pass-threshold` (default `0.5`, finite, `0.0 <= t <= 1.0`).
`--slice-field` is excluded from metric ingestion so a numeric-looking
slice tag cannot change `passed`. Questions, answers, contexts, and
references are dropped.

### `--slice-field`

Optional. The named field (record, `metadata`, `vars`, `data`, or
`testCase.vars` / `metadata`) must be a string or list of strings. Values are
stripped, matched against `CaseResult.slices` (`IDENTIFIER_PATTERN`, non-empty,
no duplicates) and stored on every row so M1 pre-declared `Policy.slices` can
test them. Invalid identifiers fail closed without echoing the value.

### Numeric optionals

When present, `latency_ms`, `cost_usd`, `tokens_in`, and `tokens_out` must be
finite and `>= 0`. `NaN`, `Inf`, and negatives are `ContractError`. Absent
fields stay `None`.

### Parsing and path controls

* `validate_fs_path` plus reject `..` path components.
* Reads: `read_text_limited(..., follow_symlinks=False)` (`O_NOFOLLOW`,
  `S_ISREG`, `MAX_INPUT_BYTES` 8 MiB).
* JSON nesting pre-check `<= 128` (O(n) brace scan, strings ignored), then
  `json.loads(..., parse_constant=...)` (RFC 8259: reject `NaN` /
  `Infinity`). `JSONDecodeError`, `RecursionError`, and `ValueError`
  (including Python 3.13 integer-digit limits) → content-free malformed JSON.
* JSONL: max 100_000 lines, max 1 MiB per line.
* CSV: stdlib `csv` only; max 100_000 rows, 256 columns, 64 KiB cells;
  duplicate headers rejected.
* `--out` is written atomically: same-directory temp file with a random
  suffix, `fsync`, `os.replace`. A symlink destination is refused; the
  target is not overwritten.

### Consequences

* Good, because the gate remains a judge of artifacts, not a host for eval
  SDKs, and the runtime dependency set does not change.
* Good, because `case_id` and slice tags are explicit, so Promptfoo/Ragas
  row order cannot silently mis-pair baseline and candidate.
* Good, because DoS and leak controls are shared, not reimplemented three
  times.
* Bad, because operators must export JSON/JSONL/CSV from those tools and
  stamp a stable `case_id`. Live `promptfoo eval` inside Randi is out of
  scope.
* Bad, because Ragas inverted metrics (lower-is-better) need an explicit
  `passed` column; the default threshold treats higher scores as better.

## Validation

* Golden fixtures map Promptfoo, OpenAI Evals JSONL, and Ragas JSON/JSONL/CSV
  to `CaseResult` rows that construct `PairedDataset`.
* BDD: `tests/features/artifact_importers.feature` (import → gate, including
  `--slice-field` → M1 `SLICE_REGRESSION`) and
  `tests/features/artifact_importers_security.feature` (missing/positional/
  duplicate ids, `..` traversal, symlink in/out, depth 129, >4300-digit int,
  oversize, zero-leak).
* `pyproject.toml` / `uv.lock` unchanged; runtime still `pydantic>=2.0`.

## Pros and Cons of the Options

### Zero-dep static importers

* Good, because it matches DeepEval import (ADR 0002, ADR 0003) and keeps
  Randi a promotion gate.
* Bad, because schema drift in vendor exports requires adapter updates.

### Optional vendor SDK extras

* Bad, because extras become an execution and supply-chain surface the gate
  does not need, and they violate the stdlib + Pydantic runtime cut.

### Shell out to vendor CLIs

* Bad, because `subprocess` of unpinned eval tools is arbitrary code
  execution with leaky stdout.

## More Information

Related: [ADR 0002](0002-hexagonal-architecture-and-gradual-ports.md),
[ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md),
[ADR 0004](0004-pure-python-statistical-core.md),
[ADR 0006](0006-change-inspector-and-security-controls.md),
[ADR 0012](0012-holm-bonferroni-guardrails-and-predeclared-slices.md).

Shared helpers: `src/randi/adapters/artifact_import.py`. CLI:
`src/randi/cli/import_cmd.py`.
