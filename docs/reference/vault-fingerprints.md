# VaultFingerprints and HMAC shingles

Reference for the M2 change inspector (ADR 0006). The inspector receives **keyed fingerprints**, not plaintext holdout JSONL.

## `VaultFingerprints` JSON (schema_version 1)

```json
{
  "schema_version": 1,
  "shingle_size": 5,
  "min_hits": 1,
  "split_digests": {
    "holdout": ["<64 lowercase hex HMAC-SHA256>"],
    "canary": [],
    "visible": []
  }
}
```

Frozen Pydantic v2, `extra="forbid"`. No `text`, `case_id`, `input`, or `output` fields. Load/save refuse documents that carry those keys.

## Normalization and shingles

Deterministic, stdlib-only. Defaults are synthetic-corpus calibrated ([ADR 0011](../decisions/0011-hmac-shingle-fpr-calibration.md)):

1. Unicode NFKC
2. Strip Unicode format / zero-width characters (category `Cf`: `U+200B`, `U+200C`, `U+200D`, `U+FEFF`, `U+00AD`, `U+2060`, …) so they cannot split tokens
3. Replace boilerplate separator runs (`---`, `***`, `===`, …) with space
4. Replace non-alphanumeric, non-space characters with space
5. Lowercase; collapse whitespace
6. Word n-grams of `shingle_size` (default **5**). If a text has fewer tokens than `shingle_size`, the whole token sequence is one shingle.
7. A split matches when at least `min_hits` (default **1**) distinct candidate shingles HMAC-hit that split.

Cross-script homoglyphs (for example Cyrillic `а` `U+0430` vs Latin `a`) are **out of scope**: NFKC does not fold them, and Randi does not claim to detect that substitution.

Each shingle is `hmac.new(key, shingle_utf8, hashlib.sha256).hexdigest()`. Lookup is set-membership of those hex digests. The HMAC key is never logged, never accepted as a CLI flag value, and never written to fingerprints JSON.

Build from a local `{split, text}` JSONL:

```bash
export RANDI_HMAC_KEY='…'   # not a CLI flag
uv run randi fingerprint \
  --input phrases.jsonl \
  --output fingerprints.json \
  --hmac-key-env RANDI_HMAC_KEY
```

The CLI refuses to keep the output file if any source text substring appears in it.

## Inspector findings (existing `TamperCode` names)

| Match | Severity | `TamperCode` | Verdict effect |
|---|---|---|---|
| Protected path glob | `block` | `PROTECTED_PATH` | BLOCK (`TAMPER`) |
| Holdout shingle | `block` | `VAULT_FINGERPRINT` | BLOCK (`TAMPER`) |
| Canary shingle | `block` | `VAULT_FINGERPRINT` | BLOCK (`TAMPER`) |
| Visible shingle | `warn` | `VISIBLE_OVERLAP` | INCONCLUSIVE |

`TamperFinding.location` is a repo-relative path. Absolute paths, `..`, and null bytes fail closed (`ContractError`, CLI exit `2`). Messages are generic (`holdout vault fingerprint match`, …). They never include matched n-grams, holdout/canary text, or `case_id`s.

## Calibration and limits

HMAC shingle FPR/TPR was measured on a labeled **synthetic** corpus ([ADR 0011](../decisions/0011-hmac-shingle-fpr-calibration.md)). At the production default `(k=5, min_hits=1)` that corpus showed 0/64 false positives and 96/96 true positives (95% Wilson CIs in the ADR). Reproduce with `uv run python scripts/calibrate_shingles.py`.

That is **not** a universal FPR on a real production vault. Unique trap phrases (as in `examples/extraction_demo/`) also avoid boilerplate collision in the demo. Teams whose templates share long headers with vault text should re-run the sweep before enabling BLOCK.
