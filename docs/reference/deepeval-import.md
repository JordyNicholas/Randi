# DeepEval import schema

Reference for `DeepEvalImportAdapter` (`src/randi/adapters/deepeval_import.py`). This is **import** mode: it reads an already-serialized DeepEval test-run. It does **not** depend on the `deepeval` package at runtime (ADR 0002, ADR 0004). Import mode is for `visible` or local use. It is **not** a trusted holdout producer (SEC-12).

## Accepted files

UTF-8, capped at 8 MiB. Any of:

* A DeepEval `EvaluationResult`-shaped object with `test_results` / `testResults` / `test_cases` / `testCases`.
* A single test-case object.
* A JSON array of test-case objects.
* JSONL, one test-case object per line.

CamelCase DeepEval 4.3.x aliases (`actualOutput`, `metricsData`, `additionalMetadata`, `tokenCost`, `completionTime`, …) are accepted.

## Explicit `case_id` (required)

Pairing is on `case_id`, never on list order. The adapter **requires** an explicit non-blank `case_id` in one of:

1. Top-level `"case_id"`
2. `"additionalMetadata"` / `"additional_metadata"` / `"metadata"` → `"case_id"` (or `"caseId"`)

Missing, blank, or positional ids (`test_case_0`, `conversational_test_case_12`) raise `ContractError` (CLI exit `2`). The DeepEval `name` field is **not** used as a fallback.

## Mapped fields

| Source | `CaseResult` |
|---|---|
| explicit `case_id` | `case_id` |
| `split` (top-level or metadata; default `visible`) | `split` (`visible` \| `holdout` \| `canary`; unknown values rejected) |
| `variant` or the CLI source variant | `variant` |
| `trial` (default `0`) | `trial` |
| `is_protected` (default `false`) | `is_protected` |
| `success` / `passed` / metric errors | `passed` (`None` = infrastructure error) |
| `abstained`, `correct` when present | three-state honesty (ADR 0003) |
| `metricsData[]` `{name, score, threshold, success, error}` | `metrics` |
| `tokenCost` | `cost_usd` |
| `completionTime` / `runDuration` (seconds) | `latency_ms` |
| SHA-256 of `input` if present, then discarded | `input_hash` |

## Never stored (zero-leak)

These DeepEval fields are read at most to hash `input`, then dropped. They never appear on `CaseResult`, in `GateReport`, or in adapter error messages:

* `input`, `actualOutput` / `actual_output`
* `expectedOutput` / `expected_output`
* `retrievalContext` / `retrieval_context`, `context`
* `turns`, metric `reason` / `verboseLogs`

`CaseResult` has no `output` field (ADR 0003).
