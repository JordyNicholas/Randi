# Glossary

Reference for terms used in ADRs and requirements. Citations are the design-review sources; they are not Randi benchmark results.

## Goodhart

When a measure becomes a target, it can cease to be a good measure. In this project: optimizing the same eval that later decides promotion.

## Promotion gate

A tool that answers whether a change may be promoted. Randi returns APPROVE, INCONCLUSIVE, or BLOCK. It is not an optimizer and not a test runner.

## Visible / holdout / canary

Disjoint `split` values, unique by `case_id` ([ADR 0003](decisions/0003-pydantic-domain-contracts-and-zero-leak.md)):

* **visible** — everyone, including an optimizer, may see these cases. The gate *reports* visible scores and does **not** decide on them.
* **holdout** — only the trusted gate job. Decision set. No per-case holdout output in reports (and `CaseResult` has no `output` field at all).
* **canary** — trap cases for memorization/copy, seen only by the gate.

## Protected

`is_protected: bool`, orthogonal to `split`. These cases must not get worse (`pass_rate_candidate < pass_rate_baseline` ⇒ BLOCK). Example: a field that is absent in the gold must be answered `null`.

## Zero-leak

Holdout/canary content is absent from published artifacts *by construction*: `CaseResult` has no `output` field. Optional `input_hash` may be stored; raw input is not.

## Paired comparison

Baseline and candidate are joined on `case_id` with the same `k` trials. Inference is on case-level differences ([arXiv 2411.00640](https://arxiv.org/abs/2411.00640)).

## pass^k

Chance that all k i.i.d. trials of a task succeed, averaged over tasks ([arXiv 2406.12045](https://arxiv.org/abs/2406.12045)).

## Abstention / confident error

Honesty decomposition:

* `abstention_rate = n_abstained / n_valid`
* `confident_error_rate = n_incorrect / n_valid`

`abstained=True` ⇒ `correct=None`. A legitimately absent field answered `null` is `abstained=False`, `correct=True`. `None` means the scorer did not produce the signal. Infrastructure errors (`passed is None`) are excluded from `n_valid`.

## VaultFingerprints

Per-vault keyed HMAC-SHA256 of normalized shingles. The inspector matches candidate text against fingerprints and never receives plaintext holdout ([ADR 0006](decisions/0006-change-inspector-and-security-controls.md)). Default `(shingle_size, min_hits)` was calibrated on a synthetic corpus ([ADR 0011](decisions/0011-hmac-shingle-fpr-calibration.md)).

## Thresholdout / Ladder

Mechanisms for reuse of a holdout under adaptive queries ([arXiv 1506.02629](https://arxiv.org/abs/1506.02629), [arXiv 1411.2664](https://arxiv.org/abs/1411.2664), [arXiv 1502.04585](https://arxiv.org/abs/1502.04585)). M5 implements them behind `randi mcp` with a SQLite query budget ([ADR 0009](decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md)). That implementation is the reusable-holdout *mechanism*, not a differential-privacy theorem. M3 still ships a separate fail-closed monotonic query counter on `HoldoutVault` for trusted `randi run`. M6's optimizer demo consumes MCP + the promotion gate; it does not live in `src/randi/` ([ADR 0010](decisions/0010-optimizer-as-consumer-not-the-gate.md)).

## Dupin

A separate project. It may consume Randi offline. Randi does not import Dupin.

## INCONCLUSIVE

Not enough evidence to APPROVE, and no BLOCK rule fired. CLI exit `10` by default.

## Unverified items

See [requirements.md](requirements.md): (1) Actions secret size (48 KB) and Check Run `neutral` — verified in M4; job exits are separate, (2) HMAC shingle FPR — empirically calibrated on a synthetic corpus (ADR 0011), not a production-corpus guarantee, (3) PyPI name `randi`.
