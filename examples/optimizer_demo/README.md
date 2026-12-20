# Optimizer consumer demo (FR-20)

A **deterministic, token-free** DSPy/GEPA-style loop that treats Randi as a
black-box promotion gate and MCP adaptive-budget oracle. Randi's core library
does **not** propose prompt or config changes ([ADR 0001](../../docs/decisions/0001-positioning-license-and-scope.md),
[ADR 0010](../../docs/decisions/0010-optimizer-as-consumer-not-the-gate.md)).

Tutorial with verified output: [docs/tutorials/optimizer-demo.md](../../docs/tutorials/optimizer-demo.md).

The untrusted search (`search.py`) loads **only** `visible.jsonl`. It never
opens `holdout_vault.jsonl`. Holdout reuse goes through `randi mcp`
(`adaptive_query` / `budget_status`). The finalist is judged by `randi compare`
(the same `GateReport` as `randi run`).

`mcp_client.py` uses `select.select` on the child's stdio pipes. That is
POSIX-only (Linux/macOS). Windows `select` supports sockets, not anonymous
pipes, so this demo client is Unix-only.

```bash
# Legitimate GEPA mutations (VENDOR then SUPPLIER alias) → APPROVE, exit 0
uv run python examples/optimizer_demo/run_demo.py --trajectory generalize --tmp /tmp/randi-opt

# Visible-only memorizer hammers the MCP budget → BLOCK, exit 20
uv run python examples/optimizer_demo/run_demo.py --trajectory overfit --tmp /tmp/randi-opt
```

Rebuild fixtures (optional): `uv run python examples/optimizer_demo/build_demo.py`

`holdout_vault.jsonl` is a **synthetic** sealed vault for the operator / `randi run`.
The trap phrase is not a production document.
