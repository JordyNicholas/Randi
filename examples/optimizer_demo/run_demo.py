"""Operator harness: MCP oracle + untrusted search + `randi compare` gate.

The search loop (``search.py``) never receives the vault path or holdout
score. This script binds them as the trusted operator would.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
from pathlib import Path
from typing import IO, Literal, cast

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from examples.optimizer_demo.build_demo import eval_rows, write_jsonl
from examples.optimizer_demo.mcp_client import McpClientError, StdioMcpClient
from examples.optimizer_demo.search import SearchOutcome, load_visible, search

ROOT = Path(__file__).resolve().parent
Trajectory = Literal["generalize", "overfit"]

HOLDOUT_SCORE = {"generalize": 1.0, "overfit": 0.0}


def start_mcp(
    *,
    budget_db: Path,
    holdout_score: float,
    max_budget: int,
    mechanism: str = "thresholdout",
    threshold: float = 0.05,
    sigma: float = 0.0,
    stderr: IO[bytes] | None = None,
) -> subprocess.Popen[bytes]:
    """Operator helper: bind holdout on argv. The search loop never sees this.

    stderr is never ``PIPE`` or ``STDOUT``. Pass a binary file, or ``None``
    (the default) to use ``DEVNULL``. An undrained stderr pipe can deadlock
    the child once the OS buffer fills.
    """
    stderr_dest = _stderr_for_child(stderr)
    argv: list[str] = [
        sys.executable,
        "-m",
        "randi",
        "mcp",
        "--budget-db",
        str(budget_db),
        "--mechanism",
        mechanism,
        "--max-budget",
        str(max_budget),
        "--holdout-score",
        str(holdout_score),
        "--threshold",
        str(threshold),
        "--sigma",
        str(sigma),
        "--rng",
        "seeded",
        "--seed",
        "42",
    ]
    return subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=stderr_dest,
        shell=False,
    )


def run_trajectory(
    trajectory: Trajectory,
    *,
    tmp: Path,
    max_budget: int = 2,
    hammer_queries: int = 4,
) -> dict[str, object]:
    visible = load_visible(ROOT / "visible.jsonl")
    budget_db = tmp / f"{trajectory}-budget.sqlite"
    stderr_path = tmp / f"{trajectory}-mcp.stderr"
    stderr_handle = stderr_path.open("wb")
    try:
        proc = start_mcp(
            budget_db=budget_db,
            holdout_score=HOLDOUT_SCORE[trajectory],
            max_budget=max_budget,
            threshold=0.05,
            sigma=0.0,
            stderr=stderr_handle,
        )
    finally:
        stderr_handle.close()
    client: StdioMcpClient | None = None
    try:
        client = StdioMcpClient(proc)
        client.initialize()
        outcome = search(
            trajectory=trajectory,
            visible=visible,
            client=client,
            hammer_queries=hammer_queries,
        )
    finally:
        if client is not None:
            client.close()
        else:
            _kill(proc)
    candidate_path = tmp / f"{trajectory}-candidate.jsonl"
    write_jsonl(
        candidate_path,
        eval_rows(outcome.selected.config, variant="candidate"),
    )
    gate = _compare(candidate_path)
    return _public_result(outcome, gate)


def _compare(candidate_path: Path) -> dict[str, object]:
    argv = [
        sys.executable,
        "-m",
        "randi",
        "compare",
        "--baseline",
        str(ROOT / "baseline.jsonl"),
        "--candidate",
        str(candidate_path),
        "--config",
        str(ROOT / "gate.toml"),
        "--format",
        "json",
    ]
    completed = subprocess.run(
        argv,
        check=False,
        capture_output=True,
        text=True,
        shell=False,
        cwd=ROOT.parent.parent,
    )
    payload: object = json.loads(completed.stdout) if completed.stdout else {}
    report = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
    return {
        "exit_code": completed.returncode,
        "decision": report.get("decision"),
        "reasons": report.get("reasons"),
        "warnings": report.get("warnings"),
    }


def _public_result(
    outcome: SearchOutcome, gate: dict[str, object]
) -> dict[str, object]:
    return {
        "trajectory": outcome.trajectory,
        "selected": outcome.selected.name,
        "visible_score": outcome.visible_score,
        "budget_exhausted": outcome.budget_exhausted,
        "budget_remaining": outcome.final_budget_remaining,
        "mcp_traces": [
            {
                "name": trace.name,
                "visible_score": trace.visible_score,
                "released_kind": trace.released_kind,
                "budget_remaining": trace.budget_remaining,
                "exhausted": trace.exhausted,
            }
            for trace in outcome.traces
        ],
        "gate": gate,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Deterministic DSPy/GEPA-style consumer of Randi MCP + the "
            "promotion gate. The optimizer never reads the holdout vault."
        )
    )
    parser.add_argument(
        "--trajectory",
        choices=("generalize", "overfit"),
        required=True,
        help="generalize: legitimate config. overfit: visible-only memorizer",
    )
    parser.add_argument(
        "--tmp",
        default=".",
        help="Directory for the operator-bound MCP budget SQLite file",
    )
    args = parser.parse_args(argv)
    tmp = Path(args.tmp).expanduser().resolve()
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        result = run_trajectory(cast(Trajectory, args.trajectory), tmp=tmp)
    except McpClientError:
        json.dump({"error": "mcp client failed"}, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 2
    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    decision = cast(dict[str, object], result["gate"]).get("decision")
    if decision == "APPROVE":
        return 0
    if decision == "INCONCLUSIVE":
        return 10
    return 20


def _stderr_for_child(stderr: object) -> int | IO[bytes]:
    if stderr == subprocess.PIPE or stderr == subprocess.STDOUT:
        raise ValueError(
            "mcp child stderr must not be PIPE or STDOUT; "
            "pass a file or None for DEVNULL"
        )
    if stderr is None:
        return subprocess.DEVNULL
    return cast(IO[bytes], stderr)


def _kill(proc: subprocess.Popen[bytes]) -> None:
    for stream in (proc.stdin, proc.stdout):
        if stream is None:
            continue
        with contextlib.suppress(BrokenPipeError, OSError):
            stream.close()
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired, OSError):
        proc.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
