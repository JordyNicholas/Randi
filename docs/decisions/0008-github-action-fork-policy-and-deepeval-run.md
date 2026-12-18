---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# GitHub Action, fork policy, GitHubReporter, and DeepEval run mode

## Context and Problem Statement

M3 can execute sealed holdout cases inside a trusted process (`randi run`). M4 must wrap that CLI in a thin GitHub Action, refuse untrusted fork events before any holdout step, publish aggregates-only reports on GitHub, and score through an optional DeepEval **run** adapter — without adding runtime dependencies or leaking holdout text.

How does the Action fail closed on forks, comment without leaking, and keep `deepeval` out of the core runtime?

## Decision Drivers

* SEC-01: never `pull_request_target` + untrusted PR checkout; forks wait on a maintainer trigger pinned to an immutable commit SHA.
* SEC-05 / SEC-10: third-party Actions pinned by full commit SHA; `run:` scripts in `action.yml` and `examples/workflows/` do not interpolate any `${{ … }}` expression (values arrive via `env:` and are quoted).
* SEC-06 / NFR-08: reports are aggregates only; untrusted text is escaped.
* NFR-02 / NFR-05: runtime stays stdlib + `pydantic>=2.0`. GitHub HTTP uses `urllib`.
* NFR-13: CLI exit `10` (INCONCLUSIVE) is a non-blocking Actions warning by default.
* FR-18: DeepEval **run** mode is a `Scorer` behind the existing `AppRunner` boundary (ADR 0007). The `deepeval` package is optional.

## Considered Options

* Composite Action + pure fork policy + stdlib `GitHubReporter` + injectable `DeepEvalRunAdapter`
* JavaScript Action with `@actions/github` and the `octokit` SDK
* `pull_request_target` so fork PRs receive holdout secrets automatically
* Add `deepeval` to `[project.dependencies]`

## Decision Outcome

Chosen option: **"Composite Action + pure fork policy + stdlib GitHubReporter + injectable DeepEvalRunAdapter"**, because the trusted boundary already exists in M3 and M4 should only add a driving adapter, a fail-closed policy, and an optional scorer.

### Consequences

* Good, because `evaluate_fork_policy` is pure (no `os.environ`, no HTTP) and unit-testable. Missing event fields fail closed.
* Good, because `GitHubReporter` uses HTTPS-only `urllib` with an explicit timeout, maps HTTP errors to `ContractError` without tokens or response bodies, and upserts a sticky PR comment via `<!-- randi-gate-report -->`.
* Good, because `DeepEvalRunAdapter` implements `Scorer` and never imports `deepeval` at module load. Tests inject metric callables. Missing `deepeval` is a `ContractError`.
* Bad, because fork PRs wait on a maintainer `workflow_dispatch`. That is slower than automatic evaluation and is accepted.
* Bad, because GitHub Apps (including `GITHUB_TOKEN`) need `checks:write` to create Check Runs. A 403 is best-effort unless `--github-check-run-required` is set.

## Validation

* Untrusted fork `pull_request` and any `pull_request_target` deny holdout.
* `workflow_dispatch` with `main` / `HEAD` / a short SHA denies; a 40-character (SHA-1) or 64-character (SHA-256) hex SHA allows.
* `GitHubReporter` writes `GITHUB_STEP_SUMMARY`, creates and updates the sticky comment, escapes untrusted text, and leaks no holdout or candidate output.
* Check Run conclusions: `APPROVE` → `success`, `INCONCLUSIVE` → `neutral` (or `failure` when `strict=True`), `BLOCK` → `failure`.
* Action job mapping: CLI `0` succeeds; `10` warns and succeeds unless `strict`; `20` and `2` fail.
* `action.yml` and `examples/workflows/*.yml` pin third-party `uses:` to 40-character SHAs and do not interpolate any `${{` expression inside `run:` blocks.
* Domain modules still do not import `adapters`, `cli`, `urllib`, `subprocess`, or `sqlite3`.
* `uv export --no-dev` remains stdlib + `pydantic>=2.0`.

## Pros and Cons of the Options

### Composite Action + pure policy + stdlib reporter + injectable scorer

* Good, because the Action is a thin wrapper around `randi check-github-event`, `randi compare` / `randi run`, and `randi github-exit`.
* Good, because tests do not need network tokens or a `deepeval` install.
* Bad, because composite Actions cannot publish a JavaScript Check Run helper; we call the REST API ourselves and must handle 403.

### JavaScript Action + octokit

* Good, because the official SDK knows pagination and retries.
* Bad, because it adds a Node toolchain and runtime dependencies this repo has rejected (NFR-02).

### `pull_request_target` + PR checkout

GitHub: `pull_request_target` runs in the context of the base repository and can access secrets. Checking out the PR head in that event is the documented compromise path ([securely using pull_request_target](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target)).

* Bad, because the gate must execute candidate code.

### `deepeval` as a core dependency

* Bad, because it pulls an LLM stack into every install and would fail the runtime-license and NFR-02 gates.

## More Information

### Fork policy (SEC-01)

Holdout is allowed only when:

1. `pull_request` and `head.repo.full_name == base.repo.full_name` (and `head.repo.fork` is not true), or
2. `push` to a trusted branch (`refs/heads/main` by default), or
3. `workflow_dispatch` whose `inputs.commit_sha` matches `^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$` (Git SHA-1 or SHA-256 object IDs). Branch names, `HEAD`, tags, and short SHAs are denied.

`pull_request_target` is always denied. Unknown events and missing fields are denied. The example `randi-fork-dispatch.yml` checks out the untrusted SHA into `untrusted/` so it cannot overwrite the trusted workflow or `action.yml`. That workflow uses `mode: run`: vault, `gate.toml`, and the baseline command come from the trusted checkout; only the candidate argv points at `untrusted/`. `compare` against fork-produced JSONL or fork `gate.toml` is forbidden (a fork could forge scores or loosen `Policy`).

### GitHubReporter

Implements the `GitHubReporter` port and the `Reporter` render contract. Markdown is reused from `MarkdownReporter` with `sanitize_external` (SEC-06). Sticky comments: `GET /repos/{owner}/{repo}/issues/{pr}/comments` then `PATCH` a **bot-authored** comment whose body contains `<!-- randi-gate-report -->` (`user.type == "Bot"` or a `[bot]` login), else `POST`. Human comments that paste the marker are ignored. Redirects and `Link: rel=next` pagination must stay on the same HTTPS origin so `Authorization` is never sent cross-origin. `owner` / `repo` cannot be `.` or `..`. Timeouts must be finite and `> 0`.

Push events have no issue number: `github_reporter_from_args` skips sticky comments instead of raising, and `examples/workflows/randi-gate.yml` sets `github-pr-comment` only when `github.event_name == 'pull_request'`. `emit_report` `ContractError`s map to CLI exit `2` with no traceback.

`head_sha` is validated only when Check Runs are requested (`--github-check-run`). `--github-summary` and sticky comments do not read `GITHUB_SHA`. This repository uses SHA-256 Git object IDs, so Actions sets `GITHUB_SHA` to 64 hex characters; Check Run `head_sha` therefore accepts 40-hex SHA-1 *or* 64-hex SHA-256. Third-party `uses:` pins stay 40-hex SHA-1 because those action repositories use SHA-1 (verified from `.github/workflows/ci.yml`).

### Verified GitHub Actions notes (unverified item #1)

Opened in this milestone:

* **Secret size limit is 48 KB** per secret ([Secrets reference](https://docs.github.com/en/actions/reference/security/secrets)). Organization / repository / environment *counts* are also documented there; they are not used by Randi.
* **Check Runs may conclude `neutral`.** The Checks REST API lists `neutral` as a `conclusion` value ([Create a check run](https://docs.github.com/en/rest/checks/runs)). Status-check documentation states that a `neutral` conclusion is treated as a success for *dependent checks in GitHub Actions* ([Check statuses and conclusions](https://docs.github.com/en/pull-requests/reference/status-checks)).
* **Actions job exit codes are a separate control.** A workflow job fails when a step exits non-zero. That is independent of a Check Run `conclusion`. Randi therefore: (a) maps CLI `10` to job success plus `::warning::` by default (`randi github-exit`); (b) may still POST a Check Run with `conclusion=neutral` for INCONCLUSIVE. Strict mode fails the job *and* maps the Check Run to `failure`.

Write permission for the Checks REST API is documented as a GitHub App permission (`checks:write`). `GITHUB_TOKEN` is an installation token for the GitHub Actions app; a 403 is treated as missing permission.

### DeepEval run scorer (`--scorer deepeval`)

`DeepEvalRunAdapter` implements `Scorer` and is selected with `randi run --scorer deepeval` (Action input `scorer: deepeval`). The `deepeval` package is **not** in `[project.dependencies]`. Install it separately (`pip install deepeval`) when you want live metrics; the adapter lazy-imports via `importlib` and raises `ContractError` (CLI exit `2`) if it is missing. Tests inject `MetricCallable`s so they never need a live LLM or a `deepeval` install. Non-finite scores map to `malformed_output`; metric exceptions/timeouts map to `infra_error`; positional `test_case_<n>` IDs are rejected. Holdout text and candidate output are not written to reports.

Related: [ADR 0002](0002-hexagonal-architecture-and-gradual-ports.md), [ADR 0005](0005-decision-policy-precedence-and-exit-codes.md), [ADR 0006](0006-change-inspector-and-security-controls.md), [ADR 0007](0007-trusted-execution-boundary.md).
