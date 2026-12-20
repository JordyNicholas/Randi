---
status: accepted
date: 2026-12-20
deciders: Jordy Nicholas
---

# Empirical FPR calibration of HMAC shingles

## Context and Problem Statement

`ChangeInspector` BLOCKs on HMAC-SHA256 shingle hits against `VaultFingerprints` ([ADR 0006](0006-change-inspector-and-security-controls.md)). Roadmap unverified item #2 recorded that the **false-positive rate on standard phrases** had not been measured. Default `shingle_size=5` and implicit `min_hits=1` were experimental starting points.

How do we calibrate `(shingle_size k, min_hits)` so BLOCK-on-fingerprint is an empirical choice, without claiming a universal FPR guarantee and without adding runtime dependencies?

## Decision Drivers

* NFR-02 / NFR-05: runtime stays stdlib + `pydantic>=2.0`. Wilson intervals use `math` only ([ADR 0004](0004-pure-python-statistical-core.md)).
* Zero-leak: calibration reports must not emit plaintext holdout or raw HMAC digests ([ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md)).
* Honesty: a synthetic labeled corpus is not a production vault. Teams with heavy shared boilerplate must re-run the sweep on their own templates before enabling BLOCK.
* Backwards compatibility: existing fingerprints JSON without `min_hits` still loads (`min_hits` defaults to 1).

## Considered Options

* Keep `(k=5, min_hits=1)` if the synthetic sweep shows 0 observed FPR and high TPR
* Raise `k` and/or `min_hits` if standard boilerplate false-positives appear at the current default and a nearby pair removes them without dropping TPR
* Treat FPR as unverified indefinitely and keep BLOCK experimental

## Decision Outcome

Chosen option: **keep production defaults `shingle_size=5`, `min_hits=1`**, justified by the measured sweep below. `min_hits` is now an explicit field on `VaultFingerprints` (and `--min-hits` on `randi fingerprint`) so operators can raise it after their own calibration.

Reproduce:

```bash
uv run python scripts/calibrate_shingles.py
```

The helper lives under `examples/shingle_calibration/` (consumer, not core). It is token-free.

### Corpus composition (synthetic, labeled)

| Role | Count | What it is |
|---|---:|---|
| Holdout vault items | 24 | Structured extraction and QA prompts/documents with unique trap tokens plus realistic domain phrasing |
| Negatives: `boilerplate` | 24 | Standard engineering / system-prompt boilerplate |
| Negatives: `same_domain` | 24 | Same-domain templates sharing vocabulary and format instructions **without** copying holdout cases |
| Negatives: `code` | 16 | Python / TypeScript snippets with common keywords and log strings |
| Positives: `verbatim` | 24 | Exact holdout copies |
| Positives: `perturbed` | 24 | Whitespace / case / punctuation perturbations (normalization should still match) |
| Positives: `partial_prompt` / `partial_code` | 48 | Unique holdout spans embedded in prompts or code literals |

HMAC key is a fixed calibration-only byte string. It is never printed.

### Sweep table (exact counts; 95% Wilson score intervals)

holdout=24, negatives=64, positives=96.

| k | min_hits | TP | FP | TN | FN | FPR | FPR 95% Wilson | TPR | TPR 95% Wilson | default |
|---:|---:|---:|---:|---:|---:|---:|---|---:|---|---|
| 3 | 1 | 96 | 25 | 39 | 0 | 0.3906 | [0.2806, 0.5131] | 1.0000 | [0.9615, 1.0000] |  |
| 3 | 2 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 3 | 3 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 4 | 1 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 4 | 2 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 4 | 3 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 5 | 1 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] | yes |
| 5 | 2 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 5 | 3 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 6 | 1 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 6 | 2 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 6 | 3 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 7 | 1 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 7 | 2 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 7 | 3 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 8 | 1 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 8 | 2 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |
| 8 | 3 | 96 | 0 | 64 | 0 | 0.0000 | [0.0000, 0.0566] | 1.0000 | [0.9615, 1.0000] |  |

Per-category false positives at `k=3, min_hits=1`: `boilerplate=1`, `same_domain=24`. All other cells in this table have `fp_by_category={}`.

### Why the default did not change

At the current production pair `(k=5, min_hits=1)` this corpus shows **0 false positives** (FPR 0.0000, 95% Wilson [0.0000, 0.0566]) and **TPR 1.0000** (95% Wilson [0.9615, 1.0000]) on 96 labeled leaks (verbatim, perturbed, and partial embeddings).

`k=3, min_hits=1` **does** false-positive on standard boilerplate (1) and on every same-domain template (24). Raising `k` to 5 (the existing default) eliminates those FPs while preserving TPR 1.0000. Raising `min_hits` at `k=5` is unnecessary on this corpus.

The 0/64 FPR is an **observed count**, not a proof that FPR is identically zero. The Wilson upper bound is about 5.7% at this sample size.

### Consequences

* Good, because unverified #2 is now an empirical synthetic-corpus result rather than an unmeasured default.
* Good, because `min_hits` is explicit and operators can raise it without a schema bump (`schema_version` stays 1; missing field defaults to 1).
* Bad, because this is **not** a production-corpus FPR. Shared verbatim headers between vault text and templates will still collide.

## Validation

* `uv run python scripts/calibrate_shingles.py` is deterministic and zero-leak.
* Unit tests cover Wilson interval sanity, calibration determinism, boilerplate-vs-leak matching, and zero-leak of reports.
* BDD: `tests/features/shingle_calibration.feature`.

## Honesty / limitations

* Synthetic corpus only. Unique trap tokens make TPR easy; they do not represent a real tenant vault.
* Do not claim a universal FPR guarantee from these numbers.
* **Re-run this sweep on your own templates before enabling BLOCK** if prompts share long boilerplate headers with vault text.
* Wilson intervals use `z = Φ^{-1}(0.975) ≈ 1.959964` (stdlib `math`). They are not bootstrap CIs and are not BCa.

Related: [ADR 0004](0004-pure-python-statistical-core.md), [ADR 0006](0006-change-inspector-and-security-controls.md), [reference/vault-fingerprints.md](../reference/vault-fingerprints.md).
