# Synthetic structured-extraction demo

Deterministic, zero-LLM-cost fixtures for `randi compare`. Tutorial with verified output: [docs/tutorials/extraction-demo.md](../../docs/tutorials/extraction-demo.md).

Trap phrases in `vault_phrases.jsonl` are **synthetic unique tokens** for fingerprinting, not production holdout documents.

```bash
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_good.jsonl \
  --config examples/extraction_demo/gate.toml
# exit 0, APPROVE

export RANDI_HMAC_KEY='demo-randi-hmac-key-not-for-production'
uv run randi compare \
  --baseline examples/extraction_demo/baseline.jsonl \
  --candidate examples/extraction_demo/candidate_cheater.jsonl \
  --config examples/extraction_demo/gate.toml \
  --diff examples/extraction_demo/cheater.diff \
  --fingerprints examples/extraction_demo/fingerprints.json \
  --hmac-key-env RANDI_HMAC_KEY
# exit 20, BLOCK (TAMPER + PROTECTED_REGRESSION; GOODHART_DIVERGENCE warning)
```

Rebuild JSONL (optional): `uv run python examples/extraction_demo/build_demo.py`
