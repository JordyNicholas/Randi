# VaultFingerprints and HMAC shingles

Reference for the M2 change inspector (ADR 0006). The inspector receives **keyed fingerprints**, not plaintext holdout JSONL.

## `VaultFingerprints` JSON (schema_version 1)

```json
{
  "schema_version": 1,
  "shingle_size": 5,
  "split_digests": {
    "holdout": ["<64 lowercase hex HMAC-SHA256>"],
    "canary": [],
    "visible": []
  }
}
```

Frozen Pydantic v2, `extra="forbid"`. No `text`, `case_id`, `input`, or `output` fields. Load/save refuse documents that carry those keys.

## Normalization and shingles (experimental)

Deterministic, stdlib-only:

1. Unicode NFKC
2. Replace boilerplate separator runs (`---`, `***`, `===`, …) with space
3. Replace non-alphanumeric, non-space characters with space
4. Lowercase; collapse whitespace
5. Word n-grams of `shingle_size` (default **5**). If a text has fewer tokens than `shingle_size`, the whole token sequence is one shingle.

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

## Unverified

The **false-positive rate of HMAC shingles on standard phrases has not been empirically calibrated on a real production corpus**. Default `shingle_size=5` is an experimental starting point. Do not treat BLOCK-on-fingerprint as a measured FPR until that calibration exists. Unique trap phrases (as in `examples/extraction_demo/`) avoid boilerplate collision in the demo; that is not a production FPR result.
