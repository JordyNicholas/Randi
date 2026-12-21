"""Stress, concurrency, crash recovery, and MCP client failure modes."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from multiprocessing import Process, Queue
from pathlib import Path
from typing import cast

import pytest
from examples.optimizer_demo.mcp_client import McpClientError, StdioMcpClient
from examples.optimizer_demo.run_demo import start_mcp
from tests.helpers import paired_cases
from tests.qa.support import assert_zero_leak, fast_policy, make_paired, mcp_server
from tests.run_support import write_vault

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.application.adaptive_query import submit_adaptive_query
from randi.cli import main
from randi.domain.adaptive import LadderParams, MechanismKind, ThresholdoutParams
from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.evaluator import evaluate
from randi.domain.models import PairedDataset, Policy
from randi.domain.noise import SeededNoise
from randi.domain.stats import paired_percentile_bootstrap, pass_at_k, percentile


def _spend_budget(db: str, max_budget: int, attempts: int, queue: Queue[int]) -> None:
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


def _consume_vault(
    state: str, vault: str, max_queries: int, attempts: int, queue: Queue[int]
) -> None:
    spent = 0
    holder = JsonlHoldoutVault(
        Path(vault),
        Path(state),
        max_queries=max_queries,
    )
    for _ in range(attempts):
        try:
            holder.consume_query()
            spent += 1
        except QueryBudgetExceeded:
            break
    queue.put(spent)


def test_multiprocess_sqlite_budget_no_overspend(tmp_path: Path) -> None:
    db = tmp_path / "budget.sqlite"
    budget = 8
    SqliteBudgetLedger(db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT)
    workers = 4
    queue: Queue[int] = Queue()
    procs = [
        Process(
            target=_spend_budget,
            args=(str(db), budget, 12, queue),
        )
        for _ in range(workers)
    ]
    try:
        for proc in procs:
            proc.start()
        spent = sum(queue.get(timeout=30) for _ in procs)
        for proc in procs:
            proc.join(timeout=30)
            assert proc.exitcode == 0
    finally:
        _reap(procs)
    snap = SqliteBudgetLedger(
        db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT
    ).snapshot()
    assert spent == budget
    assert snap.consumed == budget
    assert snap.remaining == 0
    assert snap.remaining + snap.consumed == snap.max_budget


def test_multiprocess_holdout_vault_never_exceeds_max_queries(tmp_path: Path) -> None:
    vault_path = write_vault(tmp_path / "vault.jsonl", 2)
    state = tmp_path / "state.sqlite"
    max_queries = 6
    JsonlHoldoutVault(vault_path, state, max_queries=max_queries)
    workers = 4
    queue: Queue[int] = Queue()
    procs = [
        Process(
            target=_consume_vault,
            args=(str(state), str(vault_path), max_queries, 10, queue),
        )
        for _ in range(workers)
    ]
    try:
        for proc in procs:
            proc.start()
        spent = sum(queue.get(timeout=30) for _ in procs)
        for proc in procs:
            proc.join(timeout=30)
            assert proc.exitcode == 0
    finally:
        _reap(procs)
    vault = JsonlHoldoutVault(vault_path, state, max_queries=max_queries)
    assert spent == max_queries
    assert vault.query_count() == max_queries


def test_truncated_sqlite_budget_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    SqliteBudgetLedger(path, max_budget=3, mechanism=MechanismKind.THRESHOLDOUT)
    data = path.read_bytes()
    path.write_bytes(data[:24])
    with pytest.raises(ContractError):
        SqliteBudgetLedger(path, max_budget=3, mechanism=MechanismKind.THRESHOLDOUT)


def test_truncated_wal_fails_closed_or_reopens_consistently(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = SqliteBudgetLedger(
        path, max_budget=3, mechanism=MechanismKind.THRESHOLDOUT
    )
    holder = sqlite3.connect(path, timeout=30)
    try:
        holder.execute("PRAGMA journal_mode=WAL")
        submit_adaptive_query(
            ledger=ledger,
            visible_score=0.9,
            holdout_score=0.1,
            thresholdout=ThresholdoutParams(threshold=0.0, sigma=0.0),
            ladder=None,
            noise=SeededNoise(seed=1),
        )
        wal = Path(str(path) + "-wal")
        assert wal.is_file()
        payload = wal.read_bytes()
        assert len(payload) > 8, "WAL too small to inject a truncated header"
        # Overwriting a live -wal file is a deliberate fault-injection
        # simulation. It is not a claim about OS crash or fsync semantics.
        wal.write_bytes(payload[:8])
        try:
            snap = SqliteBudgetLedger(
                path, max_budget=3, mechanism=MechanismKind.THRESHOLDOUT
            ).snapshot()
        except ContractError:
            return
        assert _integrity_check(path) == "ok"
        assert snap.remaining + snap.consumed == 3
        assert 0 <= snap.remaining <= 3
        assert 0 <= snap.consumed <= 3
        assert snap.max_budget == 3
    finally:
        holder.close()


def test_garbage_header_sqlite_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    path.write_bytes(b"SQLite format 3\x00not-a-database")
    with pytest.raises(ContractError):
        SqliteBudgetLedger(path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT)


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses file mode bits")
def test_unwritable_db_path_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    SqliteBudgetLedger(path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT)
    path.chmod(0o444)
    try:
        with pytest.raises(ContractError):
            submit_adaptive_query(
                ledger=SqliteBudgetLedger(
                    path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
                ),
                visible_score=0.9,
                holdout_score=0.1,
                thresholdout=ThresholdoutParams(threshold=0.0, sigma=0.0),
                ladder=None,
                noise=SeededNoise(seed=1),
            )
    finally:
        path.chmod(0o644)


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses file mode bits")
def test_read_only_directory_fails_closed(tmp_path: Path) -> None:
    folder = tmp_path / "locked"
    folder.mkdir()
    folder.chmod(0o555)
    try:
        with pytest.raises(ContractError):
            SqliteBudgetLedger(
                folder / "budget.sqlite",
                max_budget=2,
                mechanism=MechanismKind.THRESHOLDOUT,
            )
    finally:
        folder.chmod(0o755)


def _busy_snapshots(db: str, max_budget: int, ready_path: str) -> None:
    ledger = SqliteBudgetLedger(
        Path(db),
        max_budget=max_budget,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    Path(ready_path).write_text("ready", encoding="utf-8")
    while True:
        ledger.snapshot()


def _busy_writes(db: str, max_budget: int, ready_path: str) -> None:
    path = Path(db)
    ledger = SqliteBudgetLedger(
        path,
        max_budget=max_budget,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    params = ThresholdoutParams(threshold=0.0, sigma=0.0)
    noise = SeededNoise(seed=1)
    submit_adaptive_query(
        ledger=ledger,
        visible_score=0.99,
        holdout_score=0.01,
        thresholdout=params,
        ladder=None,
        noise=noise,
    )
    # Hold an uncommitted WRITE so SIGKILL can land inside a transaction,
    # not only after a completed commit. The first query above is committed
    # so recovery can assert consumed == 1 (this +1/-1 must roll back).
    # remaining after the committed query is max_budget - 1 (>= 1), so
    # remaining - 1 still satisfies remaining >= 0.
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE budget_state SET consumed = consumed + 1, "
            "remaining = remaining - 1 WHERE id = 1"
        )
        Path(ready_path).write_text("ready", encoding="utf-8")
        while True:
            time.sleep(0.05)
    finally:
        conn.close()


def test_sigkill_worker_then_reopen_budget_is_consistent(tmp_path: Path) -> None:
    db = tmp_path / "budget.sqlite"
    budget = 4
    SqliteBudgetLedger(db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT)
    ready = tmp_path / "ready"
    proc = Process(target=_busy_snapshots, args=(str(db), budget, str(ready)))
    proc.start()
    try:
        deadline = time.monotonic() + 10
        while not ready.is_file() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.is_file(), "worker never reached active DB work"
        pid = proc.pid
        assert pid is not None
        os.kill(pid, signal.SIGKILL)
        proc.join(timeout=10)
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=5)
    snap = SqliteBudgetLedger(
        db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT
    ).snapshot()
    assert snap.remaining + snap.consumed == budget
    assert 0 <= snap.remaining <= budget


def test_sigkill_during_active_write_then_reopen_budget_is_consistent(
    tmp_path: Path,
) -> None:
    db = tmp_path / "budget.sqlite"
    budget = 16
    SqliteBudgetLedger(db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT)
    ready = tmp_path / "ready"
    proc = Process(target=_busy_writes, args=(str(db), budget, str(ready)))
    proc.start()
    try:
        deadline = time.monotonic() + 10
        while not ready.is_file() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.is_file(), "worker never reached an active write transaction"
        pid = proc.pid
        assert pid is not None
        os.kill(pid, signal.SIGKILL)
        proc.join(timeout=10)
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=5)
    snap = SqliteBudgetLedger(
        db, max_budget=budget, mechanism=MechanismKind.THRESHOLDOUT
    ).snapshot()
    assert _integrity_check(db) == "ok"
    assert snap.remaining + snap.consumed == budget
    assert snap.consumed == 1
    assert snap.remaining == budget - snap.consumed
    assert snap.max_budget == budget
    assert 0 <= snap.remaining <= budget
    assert 0 <= snap.consumed <= budget


def test_sigterm_mcp_server_leaves_budget_consistent(tmp_path: Path) -> None:
    db = tmp_path / "budget.sqlite"
    proc = start_mcp(
        budget_db=db,
        holdout_score=0.1,
        max_budget=3,
        threshold=0.0,
        sigma=0.0,
    )
    client = StdioMcpClient(proc, timeout_seconds=3.0)
    try:
        client.initialize()
        client.adaptive_query(0.99)
        pid = proc.pid
        assert pid is not None
        os.kill(pid, signal.SIGTERM)
        proc.wait(timeout=10)
    finally:
        client.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
    snap = SqliteBudgetLedger(
        db, max_budget=3, mechanism=MechanismKind.THRESHOLDOUT
    ).snapshot()
    assert snap.remaining + snap.consumed == 3


def test_child_killed_by_signal_is_content_free(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "die.py"
    script.write_text("import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n")
    code = main(
        [
            "run",
            "--vault",
            str(write_vault(tmp_path / "vault.jsonl", 1)),
            "--query-state",
            str(tmp_path / "q.sqlite"),
            "--baseline",
            f"{sys.executable} {script}",
            "--candidate",
            f"{sys.executable} {script}",
            "--timeout",
            "5",
        ]
    )
    captured = capsys.readouterr()
    assert code in {2, 10, 20}
    assert_zero_leak(captured.out + captured.err)
    assert "Traceback" not in captured.err


def test_mcp_client_hung_server_timeout() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        shell=False,
    )
    client = StdioMcpClient(proc, timeout_seconds=0.2)
    try:
        with pytest.raises(McpClientError, match="timeout"):
            client.initialize()
    finally:
        client.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_mcp_client_abrupt_stdout_eof() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read(1)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        shell=False,
    )
    client = StdioMcpClient(proc, timeout_seconds=2.0)
    try:
        if proc.stdout is not None:
            proc.stdout.close()
        with pytest.raises(McpClientError):
            client.initialize()
    finally:
        client.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_mcp_client_broken_pipe_on_stdin(tmp_path: Path) -> None:
    ready = tmp_path / "stdio-closed"
    script = (
        "import sys\n"
        "sys.stdin.close()\n"
        "sys.stdout.close()\n"
        f"open({str(ready)!r}, 'w', encoding='utf-8').write('ready')\n"
        "import time\n"
        "time.sleep(30)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        shell=False,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.is_file() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.is_file(), "child never closed stdio"
        client = StdioMcpClient(proc, timeout_seconds=2.0)
        try:
            with pytest.raises(McpClientError):
                client.initialize()
        finally:
            client.close()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_mcp_restarts_share_budget_and_never_reset(tmp_path: Path) -> None:
    db = tmp_path / "budget.sqlite"
    for _ in range(3):
        proc = start_mcp(
            budget_db=db,
            holdout_score=0.0,
            max_budget=2,
            threshold=0.0,
            sigma=0.0,
        )
        client = StdioMcpClient(proc, timeout_seconds=3.0)
        try:
            client.initialize()
            with contextlib.suppress(McpClientError):
                client.adaptive_query(1.0)
        finally:
            client.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    snap = SqliteBudgetLedger(
        db, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
    ).snapshot()
    assert snap.remaining + snap.consumed == 2
    assert snap.consumed >= 1
    proc = start_mcp(
        budget_db=db,
        holdout_score=0.0,
        max_budget=2,
        threshold=0.0,
        sigma=0.0,
    )
    client = StdioMcpClient(proc, timeout_seconds=3.0)
    try:
        client.initialize()
        status = client.budget_status()
        assert int(cast(int, status["budget_consumed"])) == snap.consumed
        assert bool(status["exhausted"]) is (snap.remaining == 0)
    finally:
        client.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_degenerate_stats_and_evaluate() -> None:
    assert percentile([3.5], 0) == 3.5
    assert percentile([3.5], 100) == 3.5
    ties = paired_percentile_bootstrap([1.0, 1.0, 1.0], [1.0, 1.0, 1.0], n_resamples=21)
    assert ties.delta == 0.0
    assert pass_at_k([1], n_trials=1, k=4) == 0.0
    rows = paired_cases(
        3,
        baseline_error="infra",
        candidate_error="infra",
        baseline_passed=None,
        candidate_passed=None,
    )
    report = evaluate(
        PairedDataset(results=tuple(rows)), policy=fast_policy(min_cases=1)
    )
    assert report.decision in {"INCONCLUSIVE", "BLOCK"}
    policy = Policy(n_resamples=21, min_cases=1, seed=42)
    one = evaluate(
        make_paired(1, baseline_passed=False, candidate_passed=True), policy=policy
    )
    assert one.summaries[0].n_cases == 1


def test_budget_one_and_sigma_zero(tmp_path: Path) -> None:
    ledger = SqliteBudgetLedger(
        tmp_path / "b.sqlite",
        max_budget=1,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    submit_adaptive_query(
        ledger=ledger,
        visible_score=0.9,
        holdout_score=0.1,
        thresholdout=ThresholdoutParams(threshold=0.0, sigma=0.0),
        ladder=None,
        noise=SeededNoise(seed=1),
    )
    with pytest.raises(QueryBudgetExceeded):
        submit_adaptive_query(
            ledger=ledger,
            visible_score=0.9,
            holdout_score=0.1,
            thresholdout=ThresholdoutParams(threshold=0.0, sigma=0.0),
            ladder=None,
            noise=SeededNoise(seed=1),
        )
    ladder = SqliteBudgetLedger(
        tmp_path / "l.sqlite",
        max_budget=1,
        mechanism=MechanismKind.LADDER,
    )
    submit_adaptive_query(
        ledger=ladder,
        visible_score=0.2,
        holdout_score=0.8,
        thresholdout=None,
        ladder=LadderParams(eta=0.05),
        noise=SeededNoise(seed=1),
    )
    snap = ladder.snapshot()
    assert snap.r_best is not None
    assert snap.consumed == 1


def test_corrupt_query_state_header(tmp_path: Path) -> None:
    state = tmp_path / "state.sqlite"
    state.write_bytes(b"\x00\x01garbage-header")
    with pytest.raises(ContractError):
        JsonlHoldoutVault(write_vault(tmp_path / "vault.jsonl", 1), state)


def test_mcp_server_object_survives_garbage_then_initialize(tmp_path: Path) -> None:
    from io import BytesIO

    from tests.mcp_support import initialize_request

    from randi.adapters.mcp_stdio import PARSE_ERROR

    server = mcp_server(tmp_path)
    stdin = BytesIO(b"\xff\xfe not utf8\n" + (json_line(initialize_request())))
    stdout = BytesIO()
    server.serve(stdin, stdout)
    lines = stdout.getvalue().decode("utf-8").splitlines()
    first = json.loads(lines[0])
    assert first["error"]["code"] == PARSE_ERROR
    assert "serverInfo" in json.loads(lines[1])["result"]


def test_mcp_client_nested_json_is_content_free() -> None:
    writer = (
        "import sys\n"
        "sys.stdout.buffer.write(('[' * 2000 + '0' + ']' * 2000 + '\\n').encode())\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stdin.read(1)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", writer],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        shell=False,
    )
    client = StdioMcpClient(proc, timeout_seconds=2.0)
    try:
        with pytest.raises(McpClientError, match="json-rpc") as exc_info:
            client.initialize()
        message = str(exc_info.value)
        assert "[" * 20 not in message
        assert "Traceback" not in message
    finally:
        client.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def json_line(payload: dict[str, object]) -> bytes:
    return (json.dumps(payload, ensure_ascii=True) + "\n").encode("utf-8")


def _integrity_check(path: Path) -> str:
    conn = sqlite3.connect(path, timeout=30)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
    finally:
        conn.close()
    assert row is not None
    return str(row[0])


def _reap(procs: list[Process]) -> None:
    for proc in procs:
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=5)
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=5)
