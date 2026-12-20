"""Reproducible Randi benchmark harness (stdlib measurement tools only).

Timers use ``time.perf_counter``. CPU hotspots use ``cProfile`` / ``pstats``.
Allocation peaks use ``tracemalloc``.

**tracemalloc caveat:** ``tracemalloc`` measures **Python heap allocations
only**. It does **not** report total native/C RAM. Notably missing:

- ``pydantic_core`` (Rust) allocations
- SQLite C heap (WAL, page cache, ``sqlite3`` module internals)
- OpenSSL / hashlib native buffers
- OS file-cache and subprocess RSS

Do not treat peak Python allocations as a process RSS or container memory
limit. Reproduction: ``uv run python scripts/benchmark_randi.py``.

This script never prints holdout plaintext, HMAC keys, or HMAC digests.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import pstats
import subprocess
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass
from multiprocessing import Process, Queue
from pathlib import Path
from typing import TextIO

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from examples.optimizer_demo.mcp_client import (
    MAX_MCP_FRAME_BYTES,
    StdioMcpClient,
)
from examples.optimizer_demo.run_demo import start_mcp
from examples.shingle_calibration.sweep import run_calibration

from randi.adapters.inspector import DiffInspector
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.application.adaptive_query import submit_adaptive_query
from randi.cli import main as cli_main
from randi.domain.adaptive import MechanismKind, ThresholdoutParams
from randi.domain.errors import QueryBudgetExceeded
from randi.domain.fingerprints import (
    build_vault_fingerprints,
    hmac_shingle_digest,
    iter_shingles,
    matched_splits,
    normalize_text,
)
from randi.domain.models import Policy
from randi.domain.noise import SeededNoise
from randi.domain.stats import paired_percentile_bootstrap

# Synthetic tokens only. Never a production or QA holdout phrase.
_HMAC_KEY = b"benchmark-hmac-key-16"
_BOOTSTRAP_SEED = 42
_BOOTSTRAP_B = 9999
_TRACEMALLOC_CAVEAT = (
    "tracemalloc measures Python heap allocations only, not total native/C "
    "RAM (pydantic_core, SQLite C heap, hashlib native buffers)."
)

Hotspot = dict[str, object]
JsonObject = dict[str, object]


@dataclass(frozen=True)
class BenchRecord:
    name: str
    scale: str
    seconds: float
    repeats: int
    tracemalloc_peak_bytes: int
    hotspots: tuple[Hotspot, ...]

    def as_public_dict(self) -> JsonObject:
        return {
            "name": self.name,
            "scale": self.scale,
            "seconds": self.seconds,
            "repeats": self.repeats,
            "tracemalloc_peak_bytes": self.tracemalloc_peak_bytes,
            "hotspots": list(self.hotspots),
        }


def _git_head() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=_REPO_ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _hotspots(profile: cProfile.Profile, *, limit: int = 8) -> tuple[Hotspot, ...]:
    stream = io.StringIO()
    stats = pstats.Stats(profile, stream=stream)
    stats.sort_stats(pstats.SortKey.CUMULATIVE)
    stats.print_stats(limit)
    rows: list[Hotspot] = []
    for raw in stream.getvalue().splitlines():
        line = raw.strip()
        if not line or not line[0].isdigit():
            continue
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        try:
            tottime = float(parts[1])
            cumtime = float(parts[3])
        except ValueError:
            continue
        function = parts[5]
        if "benchmark_randi.py" in function:
            continue
        rows.append(
            {
                "function": function,
                "ncalls": parts[0],
                "tottime": round(tottime, 6),
                "cumtime": round(cumtime, 6),
            }
        )
        if len(rows) >= limit:
            break
    return tuple(rows)


def _measure(
    fn: Callable[[], None], *, repeats: int
) -> tuple[float, int, tuple[Hotspot, ...]]:
    """Wall time without the profiler, then tracemalloc and cProfile passes."""
    if repeats < 1:
        raise ValueError("repeats must be >= 1")
    samples: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        fn()
        samples.append(time.perf_counter() - started)
    samples.sort()
    seconds = samples[len(samples) // 2]

    tracemalloc.start()
    try:
        fn()
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    profile = cProfile.Profile()
    profile.enable()
    try:
        fn()
    finally:
        profile.disable()
    return seconds, peak, _hotspots(profile)


def _tokens(count: int) -> str:
    return " ".join(f"tok{index:05d}" for index in range(count))


def _bootstrap_pair(n: int) -> tuple[list[float], list[float]]:
    baseline = [0.1 * (index % 7) for index in range(n)]
    candidate = [
        0.1 * (index % 7) + (0.05 if index % 3 == 0 else -0.02) for index in range(n)
    ]
    return baseline, candidate


def bootstrap_pin(*, n: int, n_resamples: int, seed: int) -> JsonObject:
    """Public bootstrap pin. Scores only; no case text."""
    baseline, candidate = _bootstrap_pair(n)
    result = paired_percentile_bootstrap(
        baseline, candidate, n_resamples=n_resamples, seed=seed
    )
    return {
        "n": n,
        "n_resamples": n_resamples,
        "seed": seed,
        "delta": result.delta,
        "ci_low": result.ci_low,
        "ci_high": result.ci_high,
    }


def _bench_bootstrap(n: int, *, repeats: int) -> BenchRecord:
    baseline, candidate = _bootstrap_pair(n)

    def run() -> None:
        paired_percentile_bootstrap(
            baseline, candidate, n_resamples=_BOOTSTRAP_B, seed=_BOOTSTRAP_SEED
        )

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="paired_percentile_bootstrap",
        scale=f"n={n},B={_BOOTSTRAP_B},seed={_BOOTSTRAP_SEED}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_normalize(n_tokens: int, *, repeats: int) -> BenchRecord:
    text = _tokens(n_tokens)

    def run() -> None:
        normalize_text(text)

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="normalize_text",
        scale=f"tokens={n_tokens}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_unique_shingles(n_tokens: int, *, repeats: int) -> BenchRecord:
    text = _tokens(n_tokens)
    shingles = iter_shingles(text, 5)

    def run() -> None:
        seen: set[str] = set()
        for shingle in shingles:
            seen.add(hmac_shingle_digest(_HMAC_KEY, shingle))

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="_unique_shingle_digests",
        scale=f"tokens={n_tokens}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_matched_splits(n_tokens: int, *, repeats: int) -> BenchRecord:
    vault_text = _tokens(min(n_tokens, 64))
    fingerprints = build_vault_fingerprints(
        (("holdout", vault_text),), _HMAC_KEY, shingle_size=5
    )
    probe = _tokens(n_tokens)

    def run() -> None:
        matched_splits(fingerprints, _HMAC_KEY, probe)

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="matched_splits",
        scale=f"tokens={n_tokens}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_repeated_lookups(
    n_tokens: int, *, lookups: int, repeats: int
) -> BenchRecord:
    vault_text = _tokens(min(n_tokens, 128))
    fingerprints = build_vault_fingerprints(
        (("holdout", vault_text), ("canary", _tokens(32)), ("visible", _tokens(32))),
        _HMAC_KEY,
        shingle_size=5,
    )
    probe = _tokens(n_tokens)

    def run() -> None:
        for _ in range(lookups):
            matched_splits(fingerprints, _HMAC_KEY, probe)

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="matched_splits_repeated",
        scale=f"tokens={n_tokens},lookups={lookups}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_inspector(n_files: int, *, repeats: int) -> BenchRecord:
    policy = Policy(protected_path_globs=("secrets/**",), n_resamples=21, min_cases=1)
    contents = {
        f"pkg/file_{index:04d}.py": f"print({index})" for index in range(n_files)
    }
    contents["secrets/token.txt"] = "not-a-vault-phrase"
    fingerprints = build_vault_fingerprints(
        (("holdout", "synth vault phrase alpha bravo charlie delta echo"),),
        _HMAC_KEY,
    )
    inspector = DiffInspector(
        policy=policy,
        changed_contents=contents,
        fingerprints=fingerprints,
        hmac_key=_HMAC_KEY,
    )

    def run() -> None:
        inspector.inspect()

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="workspace_inspector",
        scale=f"files={n_files}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _budget_worker(db: str, max_budget: int, attempts: int, queue: Queue[int]) -> None:
    spent = 0
    ledger = SqliteBudgetLedger(
        Path(db),
        max_budget=max_budget,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    params = ThresholdoutParams(threshold=0.0, sigma=0.0)
    noise = SeededNoise(seed=1)
    for _ in range(attempts):
        try:
            submit_adaptive_query(
                ledger=ledger,
                visible_score=0.99,
                holdout_score=0.01,
                thresholdout=params,
                ladder=None,
                noise=noise,
            )
            spent += 1
        except QueryBudgetExceeded:
            break
    queue.put(spent)


def _bench_sqlite_contention(workers: int, *, repeats: int) -> BenchRecord:
    def run() -> None:
        with tempfile.TemporaryDirectory(prefix="randi-bench-budget-") as raw:
            db = Path(raw) / "budget.sqlite"
            budget = max(8, workers * 2)
            SqliteBudgetLedger(
                db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT
            )
            queue: Queue[int] = Queue()
            procs = [
                Process(
                    target=_budget_worker,
                    args=(str(db), budget, budget + 4, queue),
                )
                for _ in range(workers)
            ]
            try:
                for proc in procs:
                    proc.start()
                spent = sum(queue.get(timeout=60) for _ in procs)
                for proc in procs:
                    proc.join(timeout=60)
                    if proc.exitcode not in (0, None):
                        raise RuntimeError("budget worker failed")
            finally:
                for proc in procs:
                    if proc.is_alive():
                        proc.terminate()
                        proc.join(timeout=5)
            snap = SqliteBudgetLedger(
                db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT
            ).snapshot()
            if spent != snap.consumed:
                raise RuntimeError("budget contention accounting mismatch")

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="sqlite_budget_contention",
        scale=f"processes={workers}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_mcp_roundtrip(*, pad_bytes: int, repeats: int) -> BenchRecord:
    def run() -> None:
        with tempfile.TemporaryDirectory(prefix="randi-bench-mcp-") as raw:
            db = Path(raw) / "budget.sqlite"
            proc = start_mcp(
                budget_db=db,
                holdout_score=0.5,
                max_budget=8,
                threshold=0.0,
                sigma=0.0,
            )
            client = StdioMcpClient(proc, timeout_seconds=10.0)
            try:
                if pad_bytes <= 0:
                    client.initialize()
                    client.budget_status()
                else:
                    send = getattr(client, "_request")  # noqa: B009
                    send(
                        "initialize",
                        {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {
                                "name": "x" * pad_bytes,
                                "version": "0",
                            },
                        },
                    )
            finally:
                client.close()

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    label = "small" if pad_bytes <= 0 else f"near_cap_request={pad_bytes}"
    return BenchRecord(
        name="mcp_roundtrip",
        scale=label,
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_mcp_client_large_read(*, repeats: int) -> BenchRecord:
    """Near-cap receive frame. Exercises ``_read_line`` scanning, not holdout."""
    payload_len = MAX_MCP_FRAME_BYTES - 96
    writer = (
        "import json, sys\n"
        f"pad = 'x' * {payload_len}\n"
        "line = json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {'pad': pad}})\n"
        "sys.stdout.buffer.write(line.encode() + b'\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stdin.read(1)\n"
    )

    def run() -> None:
        proc = subprocess.Popen(
            [sys.executable, "-c", writer],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
        )
        client = StdioMcpClient(proc, timeout_seconds=15.0)
        try:
            read_line = getattr(client, "_read_line")  # noqa: B009
            line = read_line()
            if len(line) < payload_len:
                raise RuntimeError("mcp large frame was truncated")
        finally:
            client.close()

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="mcp_client_read_line",
        scale=f"near_cap_frame={MAX_MCP_FRAME_BYTES}",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_cli_help_cold(*, repeats: int) -> BenchRecord:
    def run() -> None:
        completed = subprocess.run(
            [sys.executable, "-m", "randi", "--help"],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise RuntimeError("randi --help failed")

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="cli_help_cold_subprocess",
        scale="randi --help",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_cli_help_inprocess(*, repeats: int) -> BenchRecord:
    def run() -> None:
        stdout = sys.stdout
        stderr = sys.stderr
        sys.stdout = io.StringIO()
        sys.stderr = io.StringIO()
        try:
            code = cli_main([])
            if code != 0:
                raise RuntimeError("in-process help failed")
        finally:
            sys.stdout = stdout
            sys.stderr = stderr

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="cli_help_inprocess",
        scale="randi --help",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def _bench_calibration(*, repeats: int) -> BenchRecord:
    def run() -> None:
        report = run_calibration()
        if report.chosen_shingle_size != 5 or report.chosen_min_hits != 1:
            raise RuntimeError("calibration defaults drifted")
        cell = next(
            item
            for item in report.cells
            if item.shingle_size == 5 and item.min_hits == 1
        )
        if cell.confusion.fp != 0 or cell.confusion.tp != 96:
            raise RuntimeError("calibration counts drifted")

    seconds, peak, hotspots = _measure(run, repeats=repeats)
    return BenchRecord(
        name="shingle_calibration_sweep",
        scale="k=3..8,min_hits=1..3",
        seconds=seconds,
        repeats=repeats,
        tracemalloc_peak_bytes=peak,
        hotspots=hotspots,
    )


def run_suite() -> tuple[tuple[BenchRecord, ...], JsonObject]:
    records = (
        _bench_bootstrap(30, repeats=2),
        _bench_bootstrap(300, repeats=1),
        _bench_bootstrap(3000, repeats=1),
        _bench_normalize(1_000, repeats=3),
        _bench_normalize(5_000, repeats=2),
        _bench_normalize(20_000, repeats=1),
        _bench_unique_shingles(1_000, repeats=2),
        _bench_unique_shingles(5_000, repeats=1),
        _bench_unique_shingles(20_000, repeats=1),
        _bench_matched_splits(1_000, repeats=2),
        _bench_matched_splits(5_000, repeats=1),
        _bench_matched_splits(20_000, repeats=1),
        _bench_repeated_lookups(1_000, lookups=50, repeats=1),
        _bench_repeated_lookups(5_000, lookups=20, repeats=1),
        _bench_repeated_lookups(20_000, lookups=5, repeats=1),
        _bench_inspector(10, repeats=2),
        _bench_inspector(100, repeats=1),
        _bench_inspector(1_000, repeats=1),
        _bench_sqlite_contention(1, repeats=1),
        _bench_sqlite_contention(4, repeats=1),
        _bench_sqlite_contention(8, repeats=1),
        _bench_mcp_roundtrip(pad_bytes=0, repeats=1),
        _bench_mcp_roundtrip(pad_bytes=60_000, repeats=1),
        _bench_mcp_client_large_read(repeats=1),
        _bench_cli_help_cold(repeats=3),
        _bench_cli_help_inprocess(repeats=2),
        _bench_calibration(repeats=1),
    )
    pin = bootstrap_pin(n=30, n_resamples=_BOOTSTRAP_B, seed=_BOOTSTRAP_SEED)
    pin_small = bootstrap_pin(n=20, n_resamples=400, seed=_BOOTSTRAP_SEED)
    return records, {"n30_b9999": pin, "n20_b400": pin_small}


def render_markdown(
    records: tuple[BenchRecord, ...],
    *,
    pins: JsonObject,
    git_head: str,
) -> str:
    lines = [
        "# Randi benchmark",
        "",
        f"- git: `{git_head}`",
        f"- python: `{sys.version.split()[0]}`",
        f"- caveat: {_TRACEMALLOC_CAVEAT}",
        "",
        "| Suite | Scale | Seconds | Peak Python alloc (bytes) | Top hotspot |",
        "|---|---|---:|---:|---|",
    ]
    for record in records:
        top = ""
        if record.hotspots:
            first = record.hotspots[0]
            top = f"{first['function']} ({first['cumtime']}s)"
        lines.append(
            f"| {record.name} | {record.scale} | {record.seconds:.6f} | "
            f"{record.tracemalloc_peak_bytes} | {top} |"
        )
    lines.extend(
        [
            "",
            "## Bootstrap determinism pins (scores only)",
            "",
            "```json",
            json.dumps(pins, indent=2, sort_keys=True),
            "```",
            "",
        ]
    )
    return "\n".join(lines) + "\n"


def render_json(
    records: tuple[BenchRecord, ...],
    *,
    pins: JsonObject,
    git_head: str,
) -> str:
    payload: JsonObject = {
        "git_head": git_head,
        "python": sys.version.split()[0],
        "tracemalloc_caveat": _TRACEMALLOC_CAVEAT,
        "bootstrap_pins": pins,
        "results": [record.as_public_dict() for record in records],
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark Randi with stdlib timers, cProfile, and tracemalloc. "
            "tracemalloc is Python-heap only (not native/C RAM). Never prints "
            "holdout plaintext."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Write machine-readable JSON to stdout instead of Markdown",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        help="Also write JSON to this path (contents never include holdout text)",
    )
    args = parser.parse_args(argv)
    git_head = _git_head()
    records, pins = run_suite()
    markdown = render_markdown(records, pins=pins, git_head=git_head)
    payload = render_json(records, pins=pins, git_head=git_head)
    if args.json_out is not None:
        args.json_out.write_text(payload, encoding="utf-8")
    output: TextIO = sys.stdout
    if args.json:
        output.write(payload)
    else:
        output.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
