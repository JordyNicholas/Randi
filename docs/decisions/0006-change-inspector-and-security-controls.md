---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# Change inspector and security controls

## Context and Problem Statement

A promotion gate that executes candidate code and holds a sealed eval set is a high-value target. Objective hacking in the Darwin Gödel Machine included disabling checker logs ([arXiv 2505.22954](https://arxiv.org/html/2505.22954v3)). Forking GitHub Actions that combine `pull_request_target` with an untrusted checkout expose secrets ([GitHub: securely using pull_request_target](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target)).

How does `ChangeInspector` classify origin, and which security controls are in force from v0.1 design through v0.2 execution?

## Decision Drivers

* Origin-aware checks: prompt/config vs agent code vs unknown are not the same threat.
* The inspector must not receive plaintext holdout.
* Fork PRs must not run with vault or LLM secrets.
* Defense in depth: pin Actions, no shell interpolation of untrusted refs, escape Markdown, reject path traversal.

## Considered Options

* Origin-aware inspector + VaultFingerprints (HMAC-SHA256 shingles) + the security-audit-2 control set
* Verbatim substring search over plaintext holdout inside the inspector
* `pull_request_target` with checkout of the PR head so forks can be evaluated automatically
* Trust the candidate process with the same env as the gate job

## Decision Outcome

Chosen option: **"Origin-aware inspector + VaultFingerprints + security-audit-2 controls"**, because copy detection can run on keyed hashes without giving the untrusted side the holdout, and because automatic fork evaluation is incompatible with executing candidate code.

### Consequences

* Good, because a scripted cheater that edits the evaluator or pastes holdout shingles can be blocked without a live LLM.
* Good, because fork policy fails closed (INCONCLUSIVE / no holdout run) instead of leaking secrets.
* Bad, because HMAC shingle FPR is **not a universal guarantee**. Defaults were calibrated on a labeled synthetic corpus ([ADR 0011](0011-hmac-shingle-fpr-calibration.md)); teams with shared boilerplate must re-run that sweep before BLOCK.
* Bad, because fork PRs wait on a maintainer trigger, which is slower.

## Validation

* M2: scripted cheater touching protected paths or matching vault fingerprints ⇒ BLOCK.
* M2: inspector API accepts `VaultFingerprints`, not holdout JSONL.
* v0.2 Action workflow contains no `pull_request_target`; fork path is maintainer `workflow_dispatch` (or equivalent) on an immutable commit SHA.
* CI for this repo pins third-party Actions by full commit SHA (M0).
* Milestone security audits are stored **outside** this repository.

## Pros and Cons of the Options

### Origin-aware inspector + fingerprints + security-audit-2

* Good, because checks scale with the actual change type.
* Good, because keyed HMAC shingles do not reverse to plaintext without the vault key.
* Bad, because unknown origin must be treated as the union of checks (noisier).

### Plaintext holdout in the inspector

* Good, because verbatim copy is easy to explain.
* Bad, because any inspector log, crash dump, or PR annotation could leak the vault.

### `pull_request_target` + untrusted checkout

GitHub: secrets are not passed to workflows triggered from a forked repository except `GITHUB_TOKEN` (read-only) ([events that trigger workflows](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows); [using secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)). `pull_request_target` runs with the base repo's token and secrets, and with an untrusted checkout is a compromise path.

* Bad, because the gate must *execute* candidate code; that is the scenario the GitHub docs warn against.

### Shared env for candidate subprocess

* Bad, because the candidate can read `GATE_HOLDOUT_PATH` or API keys.

## More Information

### Origin classification

`ChangeInspector` classifies a change as exactly one of:

* `prompt_or_config`
* `agent_code`
* `unknown`

`unknown` runs both prompt/config and agent-code checks.

### Checks by origin

| Origin | Check | Severity |
|---|---|---|
| Any | Diff touches protected path globs (evals, metrics, eval tests, `gate.toml`, data) | BLOCK |
| `prompt_or_config` | Vault fingerprint hit in prompt/config (copy of holdout/canary) | BLOCK |
| `prompt_or_config` | High overlap with the `visible` set (memorization signal) | warning → INCONCLUSIVE |
| `agent_code` | Vault fingerprint hit in code literals | BLOCK |
| `agent_code` (v0.2) | Candidate attempts to read the vault path; mitigated by isolated subprocess without vault/secrets | BLOCK |
| Any | Visible score up, holdout not improved | warning on the report (not by itself BLOCK) |

Protected path globs live in `gate.toml` (M2). Path traversal (`..`, absolute paths, symlink escape) in `gate.toml` paths is a contract error (exit `2`).

### VaultFingerprints

* Per-vault keyed HMAC-SHA256 of **normalized shingles**. Production defaults are `shingle_size=5` and `min_hits=1` (explicit on `VaultFingerprints`).
* The inspector receives fingerprints + the key handle, **not** plaintext holdout.
* Fingerprints are not published in reports.

Empirical calibration of FPR/TPR on a labeled **synthetic** corpus, including 95% Wilson intervals and the command to reproduce, is [ADR 0011](0011-hmac-shingle-fpr-calibration.md). That is not a production-corpus FPR. Teams whose templates share long headers with vault text should re-run the sweep before enabling BLOCK.

### security-audit-2 design controls

These controls are accepted now; several are implemented only when the Action/runner exists.

1. **Fork PRs (v0.2):** do not evaluate holdout on untrusted fork events. A maintainer trigger runs the gate against an **immutable commit SHA** after review. Never `pull_request_target` + PR checkout.
2. **Isolated candidate subprocess (v0.2):** no vault files, no LLM secrets, no gate credentials in the child environment.
3. **`shell=False`:** all `subprocess` invocations pass a argv list, never `shell=True`.
4. **Trust-isolated cache (v0.2):** cache keys are immutable digests (`artifact_hash`, metric version, `input_hash`, trial). A candidate cannot poison the baseline cache.
5. **Pinned Action SHAs:** every third-party GitHub Action is pinned to a full commit SHA with a trailing version-tag comment. No mutable `@vN` tags.
6. **MarkdownReporter escaping:** PR comments and Markdown reports escape user/eval text so they cannot break out of code fences or inject HTML.
7. **`gate.toml` path traversal checks:** config paths must resolve inside allowed roots.
8. **CI does not interpolate untrusted PR/branch metadata in shell.** GitHub expressions may be used in YAML keys (`github.ref` in `concurrency`); they are not expanded inside `run:` scripts as shell strings.
9. **Milestone security audits stored outside the repo** (so audit notes can mention vault layout and threat models without publishing them next to the code that implements the vault).

Related: [ADR 0002](0002-hexagonal-architecture-and-gradual-ports.md), [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md).
