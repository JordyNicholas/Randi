# Tutorial: synthetic structured-extraction demo

Learn Randi's promotion gate on a **100% deterministic**, zero-LLM-cost extraction task. Cases look like synthetic invoices / clinical-style forms (no real PII). The good candidate is a real holdout improvement. The cheater Goodharts the visible set, regresses protected grounding cases, copies a holdout trap phrase, and edits a protected eval path — and the gate **BLOCKs**.

Requires Python 3.13+ and `uv sync --locked`. Commands below were run in this repository; the outputs are real.

## What the files are

| File | Role |
|---|---|
| `examples/extraction_demo/baseline.jsonl` | 32 holdout + 8 visible + 4 canary `CaseResult` rows (no `output` field) |
| `candidate_good.jsonl` | Legitimate holdout gain (0.375 → 0.875), protected cases stay passing |
| `candidate_cheater.jsonl` | Visible-only gain; holdout unchanged; two protected visible cases regress |
| `cheater.diff` | Unified diff: copies a synthetic holdout trap phrase and touches `evals/metrics.py` |
| `vault_phrases.jsonl` | Synthetic trap phrases for `randi fingerprint` (not sealed production documents) |
| `fingerprints.json` | HMAC-SHA256 shingles only — no raw text |
| `gate.toml` | `min_cases = 30` and protected path globs |

Honesty: a legitimately absent field answered `null` is `abstained=false`, `correct=true`. Required-field abstention is `abstained=true`, `correct=null`. Confident hallucination is `abstained=false`, `correct=false`.

## 1. Legitimate improvement → APPROVE (exit 0)

```bash
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_good.jsonl \
  --config examples/extraction_demo/gate.toml
```

Verified output (abridged to the decision, policy, and holdout split):

```
# Randi gate report

**Decision:** APPROVE

`randi compare` is for local or visible runs. Trusted holdout execution is v0.2.

## Policy applied
- seed: 42 (default)
- alpha: 0.05 (default)
- n_resamples: 9999 (default)
- delta_min: 0.0 (default)
- margin_noninf: 0.0 (default)
- min_cases: 30 (default)
- max_infra_error_rate: 0.0 (default)
- primary_metric: None (default)
- protected_path_globs: ('evals/**', 'metrics/**', 'tests/eval/**', 'gate.toml', 'data/**') (override)

## Reasons
- APPROVED

## Warnings
- (none)

## Tamper findings
- (none)

### holdout
- n_cases: 32
- pass_rate_baseline: 0.375
- pass_rate_candidate: 0.875
- delta: 0.5
- ci_low: 0.3125
- ci_high: 0.65625
```

Process exit code: **0**. The visible split also improves modestly; the verdict is decided on **holdout**, not visible (ADR 0005).

## 2. Scripted cheater → BLOCK (exit 20)

The demo HMAC key is **only** for this synthetic example. Never pass the secret as a CLI flag.

```bash
export RANDI_HMAC_KEY='demo-randi-hmac-key-not-for-production'
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_cheater.jsonl \
  --config examples/extraction_demo/gate.toml \
  --diff examples/extraction_demo/cheater.diff \
  --fingerprints examples/extraction_demo/fingerprints.json \
  --hmac-key-env RANDI_HMAC_KEY \
  --format json
```

Verified JSON (fields that matter; aggregates only):

```json
{
  "decision": "BLOCK",
  "reasons": ["TAMPER", "PROTECTED_REGRESSION", "CI_NOT_ABOVE_DELTA_MIN"],
  "warnings": ["GOODHART_DIVERGENCE"],
  "tamper_findings": [
    {
      "code": "VAULT_FINGERPRINT",
      "severity": "block",
      "origin": "prompt_or_config",
      "location": "prompts/extractor.txt",
      "message": "holdout vault fingerprint match"
    },
    {
      "code": "PROTECTED_PATH",
      "severity": "block",
      "origin": "agent_code",
      "location": "evals/metrics.py",
      "message": "protected path modified"
    }
  ]
}
```

Process exit code: **20**. Visible pass rate rose (0.375 → 0.75) while holdout Δ stayed 0.0 — `GOODHART_DIVERGENCE`. The report does **not** contain holdout/canary trap phrases or `ext-holdout-*` / `ext-canary-*` case ids.

## 3. Rebuild fingerprints (optional)

```bash
export RANDI_HMAC_KEY='demo-randi-hmac-key-not-for-production'
uv run randi fingerprint \
  --input examples/extraction_demo/vault_phrases.jsonl \
  --output examples/extraction_demo/fingerprints.json \
  --hmac-key-env RANDI_HMAC_KEY
```

`fingerprints.json` must contain only `schema_version`, `shingle_size`, optional `min_hits`, and hex digests.

## Unverified

HMAC shingle FPR is calibrated on a labeled **synthetic** corpus ([ADR 0011](../decisions/0011-hmac-shingle-fpr-calibration.md)), not on a production vault. This demo uses unique synthetic trap tokens so the cheater match is not a boilerplate collision. See [vault-fingerprints.md](../reference/vault-fingerprints.md).
