---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# Trusted execution boundary: scrubbed subprocess, digest-keyed cache, fail-closed vault

## Context and Problem Statement

v0.1 `randi compare` judges already-produced eval files. Those files are not a trusted holdout path: a PR can forge JSONL. M3 must execute baseline and candidate on sealed cases inside a trusted process.

If the child inherits the parent environment, it can read HMAC keys, vault paths, and LLM tokens (ADR 0006). If the result cache keys on argv strings or raw case text, a rewritten candidate or a copied holdout payload can poison or leak the cache. If the vault has no query budget, repeated `randi run` invocations reuse the holdout without bound.

How does the trusted execution core isolate the candidate, cache results, and refuse over-budget holdout queries?

## Decision Drivers

* Candidate subprocesses must not see vault paths, HMAC keys, API tokens, or other secrets.
* All subprocess invocations use `shell=False` (ADR 0006).
* `CaseResult` still has no `output` field (ADR 0003). Cache rows and reports must not store raw holdout input or raw candidate stdout/stderr.
* Cache keys must be immutable SHA-256 digests so a content change is a miss.
* Query-budget exhaustion must fail closed with a content-free error (no holdout text, no holdout `case_id`s).
* Runtime remains stdlib + `pydantic>=2.0` (ADR 0004). SQLite is stdlib.

## Considered Options

* Scrubbed `SubprocessAppRunner` + `SqliteCache` keyed by digests + JSONL vault with a monotonic SQLite query counter
* Inherit `os.environ` and rely on the caller not to export secrets
* Cache by argv and `case_id` only (no artifact or payload digest)
* Treat query-budget exhaustion as an INCONCLUSIVE `GateReport` (ADR 0005 listed this as a future Action/MCP mapping)

## Decision Outcome

Chosen option: **"Scrubbed subprocess + digest-keyed SQLite cache + fail-closed vault query counter"**, because isolation, cache integrity, and budget refusal must not depend on caller hygiene, and because producing a verdict after the budget is exhausted is still a holdout query.

### Consequences

* Good, because the child environment is constructed from an explicit allowlist (`PATH` and locale variables by default) plus caller-supplied non-secret names/values. Names that look like secrets (`RANDI_*`, `GATE_*`, `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `HMAC`, `CREDENTIAL`, `VAULT`, `PRIVATE`) are refused.
* Good, because cache keys are `case_digest`, `runner_digest` (argv + resolved executable bytes + file-argument bytes + timeout/byte cap + the actual scrubbed child env, including `PATH`), `scorer_digest`, `trial_index`, and `schema_version`. Changing case payload, a PATH-resolved binary, an inherited allowlisted env value, or the scorer spec is a miss.
* Good, because budget exhaustion raises `QueryBudgetExceeded` (a `ContractError`) and the CLI exits `2` without a report that could leak identifiers.
* Bad, because a small holdout with `--max-queries` set low will error instead of returning INCONCLUSIVE. The GitHub Action (M4) may map that exit differently; this CLI contract stays fail-closed.
* Bad, because hashing command artifacts on each `runner_digest` call costs I/O. File hashes are memoized by `(path, mtime, size)` only.

## Validation

* Candidate subprocess tests dump `os.environ` and must not contain parent HMAC/API/vault values.
* `AppRunner.invoke` rejects a bare `str` command (a `str` is a `Sequence[str]`) so `shell=False` cannot be bypassed by accident.
* Shell metacharacter argv (`; touch …`) does not create the marker file.
* Timeout, non-zero exit, truncated output, and malformed JSON map to content-free `CaseResult.error` codes (`timeout`, `nonzero_exit`, `output_truncated`, `malformed_output`) with `passed is None`.
* `SqliteCache` uses parameterized SQL; injection-shaped keys are invalid digests. Schema `user_version` mismatch is a contract error.
* Vault query counter is monotonic across processes; `--max-queries` exhaustion does not emit holdout text or `case_id`s.
* Markdown/JSON reports from `randi run` contain neither raw holdout phrases nor candidate stderr.
* Domain modules do not import `subprocess`, `sqlite3`, adapters, or the CLI.
* `GitHubReporter` is implemented in M4 ([ADR 0008](0008-github-action-fork-policy-and-deepeval-run.md)).

## Pros and Cons of the Options

### Scrubbed subprocess + digest cache + fail-closed counter

* Good, because the trusted job can run untrusted candidate code without handing it the vault.
* Good, because cache hits do not re-expose holdout text: only structured `CaseResult` metadata is stored.
* Bad, because callers must pass commands as argv (shlex-split in the CLI, never `shell=True`).

### Inherit parent environment

* Bad, because a single exported `RANDI_HMAC_KEY` or `GATE_HOLDOUT_PATH` becomes visible to the candidate.

### Cache by argv and `case_id`

* Bad, because editing `candidate.py` in place would hit a stale row, and `case_id` is not a content hash.

### Budget exhaustion as INCONCLUSIVE

ADR 0005 named query-budget exceeded as an INCONCLUSIVE reason for v0.2 Action/MCP policy. M3 does not produce a `GateReport` in that case: evaluating holdout after the budget is gone is the thing the counter exists to stop. Exit `2` is the fail-closed CLI mapping. M4 may wrap that as a non-blocking check conclusion; that is an Action policy, not a change to this boundary.

## More Information

Ports added in M3: `AppRunner`, `Scorer`, `HoldoutVault`, `ResultCache`. `GitHubReporter` and DeepEval **run** mode are M4 ([ADR 0008](0008-github-action-fork-policy-and-deepeval-run.md)).

Default child env allowlist: `PATH`, `LANG`, `LC_ALL`, `LC_CTYPE`, `LC_MESSAGES`, `TZ`. The CLI `--pass-env` and `--set-env` extend that set and are still subject to the secret-name refusal.

Per-invocation timeout covers stdin write, `wait`, and output pumps on one deadline. Stdin is fed from a daemon thread so a candidate that never reads a large payload cannot hang the gate. Output is read with `os.read` (available-byte semantics, not `BufferedReader.read(4096)`). After the direct child exits, the runner kills the child's process group so grandchildren cannot hold stdout open; if pumps do not reach EOF in the grace period, the outcome is truncated (fail-closed), not a silent empty success.

The child `cwd` is an empty temporary directory so relative reads do not start next to the vault file.

The query-counter SQLite file (default `<vault>.queries.sqlite`) is not HMAC-protected. Resetting or deleting it resets the budget. Isolation is the trusted job's OS user and filesystem permissions; a candidate running as that same user can still touch the file if it learns the path. Do not pass the path to the child.

Related: [ADR 0002](0002-hexagonal-architecture-and-gradual-ports.md), [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md), [ADR 0005](0005-decision-policy-precedence-and-exit-codes.md), [ADR 0006](0006-change-inspector-and-security-controls.md).
