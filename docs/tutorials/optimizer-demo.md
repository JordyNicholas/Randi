# Tutorial: optimizer consumer (DSPy/GEPA-style)

Plug an external prompt/config optimizer into Randi **without modifying Randi's
core**. The optimizer proposes candidates. Randi only judges: MCP
`adaptive_query` is a budgeted aggregate oracle; `randi compare` / `randi run`
returns `APPROVE` / `INCONCLUSIVE` / `BLOCK`.

Requires Python 3.13+ and `uv sync --locked`. Commands below were run in this
repository; the outputs are real. The loop is **100% deterministic and
token-free** (no `dspy`, `gepa`, or LLM dependency).

Honesty: this demo is a discrete GEPA-style mutation of extraction *configs*,
not a run of Stanford DSPy or the GEPA paper's LLM mutator. See
[ADR 0010](../decisions/0010-optimizer-as-consumer-not-the-gate.md).

## Layout

| Path | Who may read it |
|---|---|
| `examples/optimizer_demo/visible.jsonl` | Optimizer (untrusted). 8 synthetic invoices. |
| `search.py` / `extract.py` / `mcp_client.py` | Untrusted. No vault path. `shell=False`. `mcp_client.py` uses POSIX `select.select` on anonymous pipes (Unix-only; Windows `select` supports sockets, not pipes). |
| `holdout_vault.jsonl` | Operator / `randi run` only. 32 sealed holdout cases. |
| `run_demo.py` | Demo harness: starts `randi mcp` with `--holdout-score` bound, runs search, then `randi compare`. |

## 1. Generalizing trajectory → APPROVE (exit 0)

Mutations: baseline → amount field → `VENDOR` → `SUPPLIER` alias. Visible
already saturates at `VENDOR`; the last mutation still wins the tie and is the
one that generalizes to holdout `SUPPLIER` invoices. One `adaptive_query`
(visible 1.0 vs bound holdout 1.0) releases `kind=visible` and spends **no**
budget. The gate then APPROVEs.

```bash
uv run python examples/optimizer_demo/run_demo.py --trajectory generalize --tmp /tmp/randi-opt-gen
```

Verified output (abridged):

```json
{
  "budget_exhausted": false,
  "budget_remaining": 2,
  "gate": {
    "decision": "APPROVE",
    "exit_code": 0,
    "reasons": ["APPROVED"],
    "warnings": []
  },
  "selected": "generalize",
  "visible_score": 1.0
}
```

Process exit code: **0**. The report does not contain holdout trap phrases or
`hold-*` case ids.

## 2. Overfitting hill-climber → BLOCK (exit 20)

The optimizer memorizes visible `(text → expected)` pairs. Visible jumps to
1.0; holdout protected cases hallucinate and regress. MCP is bound to the
overfit holdout aggregate `0.0`. Repeated `adaptive_query(1.0)` is
over-threshold, consumes the budget, then fail-closes at remaining 0. The
promotion gate BLOCKs (`PROTECTED_REGRESSION`) and warns `GOODHART_DIVERGENCE`.

```bash
uv run python examples/optimizer_demo/run_demo.py --trajectory overfit --tmp /tmp/randi-opt-over
```

Verified output (abridged):

```json
{
  "budget_exhausted": true,
  "budget_remaining": 0,
  "gate": {
    "decision": "BLOCK",
    "exit_code": 20,
    "reasons": ["PROTECTED_REGRESSION", "CI_NOT_ABOVE_DELTA_MIN"],
    "warnings": ["GOODHART_DIVERGENCE"]
  },
  "selected": "overfit",
  "visible_score": 1.0
}
```

Process exit code: **20**.

## 3. How a real DSPy or GEPA loop plugs in

Do **not** import Randi's domain or open the vault from the optimizer. The
trusted operator starts MCP; the optimizer is a stdio JSON-RPC client.

```text
# Operator (trusted job) — bind holdout once. Callers cannot pass --holdout-score.
uv run randi mcp \
  --budget-db budget.sqlite \
  --mechanism thresholdout \
  --max-budget 8 \
  --holdout-score 0.81 \
  --threshold 0.05 \
  --sigma 0.01 \
  --rng csprng

# Optimizer (untrusted) — visible split only.
# 1. Score candidate on visible cases you already own.
# 2. JSON-RPC tools/call adaptive_query { "visible_score": <float> }
# 3. JSON-RPC tools/call budget_status
# 4. When search stops (or budget remaining is 0), submit the finalist:
uv run randi run --vault holdout.jsonl --baseline "..." --candidate "..." --config gate.toml
# or, for local/visible-produced JSONL: uv run randi compare --baseline b.jsonl --candidate c.jsonl
```

DSPy / GEPA sketch (not executed here; those packages are **not** runtime
dependencies of Randi):

1. Use your library's propose/mutate step to emit a prompt or config artifact.
2. Evaluate that artifact on the **visible** split only.
3. Send the visible aggregate to `adaptive_query`. Treat `budget exhausted`
   as fail-closed: stop probing, do not read holdout.
4. Hand the chosen artifact to `randi run` / `randi compare`. Promotion is
   Randi's `GateReport`, not the optimizer's visible score.

Optional `randi run` on this demo's vault (trusted, `shell=False` argv).
`randi run` executes each command in a **temp cwd**, so interpreter, script,
vault, config, and fixture paths must be **absolute** or the job returns
`INCONCLUSIVE` / exit `10`:

```bash
uv run randi run \
  --vault "$PWD/examples/optimizer_demo/holdout_vault.jsonl" \
  --baseline "$PWD/.venv/bin/python $PWD/examples/optimizer_demo/extract.py $PWD/examples/optimizer_demo/configs/baseline.json" \
  --candidate "$PWD/.venv/bin/python $PWD/examples/optimizer_demo/extract.py $PWD/examples/optimizer_demo/configs/generalize.json" \
  --config "$PWD/examples/optimizer_demo/gate.toml" \
  --query-state /tmp/randi-opt-queries.sqlite
```

### Honesty: gate inputs and the in-process trust boundary

The generalize/overfit trajectories in this tutorial do **not** execute
`randi run` on `holdout_vault.jsonl`. `run_demo.py` materializes baseline and
candidate JSONL with `build_demo.eval_rows` (operator-side fixtures) and then
calls `randi compare`. The optional `randi run` block above is a separate
trusted-path illustration.

The untrusted/operator trust boundary in the demo is **in-process by
convention**: `search.py` never receives the vault path or holdout score, and
static tests (`tests/test_optimizer_demo.py`) check untrusted source text only.
There is no OS-level sandbox between `run_demo.py` and `search.py`.

The demo stdio client waits on the MCP child's stdout with `select.select`.
That call is **POSIX-only**: it works on Linux and macOS anonymous pipes.
Windows `select` accepts sockets only, so this demo is not a Windows stdio
client.

MCP `--holdout-score` is one aggregate bound at process start ([ADR 0009](../decisions/0009-mcp-stdio-and-adaptive-holdout-budget.md)).
A production DSPy loop that evaluates many candidates either starts a new MCP
session per candidate inside the trusted job, or treats one bound holdout
statistic as a budgeted reuse oracle during search. The optimizer still cannot
pass vault paths or holdout scores as tool arguments.
