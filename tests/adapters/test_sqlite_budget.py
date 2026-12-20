"""Atomic SQLite budget ledger: monotonic, fail-closed, no races."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.application.adaptive_query import submit_adaptive_query
from randi.domain.adaptive import MechanismKind, ThresholdoutParams
from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.infra import BUDGET_SCHEMA_VERSION
from randi.domain.noise import SeededNoise


def _ledger(path: Path, *, max_budget: int = 2) -> SqliteBudgetLedger:
    return SqliteBudgetLedger(
        path,
        max_budget=max_budget,
        mechanism=MechanismKind.THRESHOLDOUT,
    )


def _consume(ledger: SqliteBudgetLedger) -> None:
    submit_adaptive_query(
        ledger=ledger,
        visible_score=0.9,
        holdout_score=0.1,
        thresholdout=ThresholdoutParams(threshold=0.0, sigma=0.0),
        ladder=None,
        noise=SeededNoise(seed=1),
    )


def test_init_snapshot_full_budget(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path / "budget.sqlite", max_budget=5)
    snap = ledger.snapshot()
    assert snap.remaining == 5
    assert snap.consumed == 0
    assert snap.max_budget == 5
    assert snap.schema_version == 1
    assert snap.threshold_gamma is None
    assert snap.exhausted is False


def test_consume_is_monotonic_and_conserved(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)
    _consume(ledger)
    snap = ledger.snapshot()
    assert snap.remaining == 1
    assert snap.consumed == 1
    _consume(ledger)
    snap = ledger.snapshot()
    assert snap.remaining == 0
    assert snap.consumed == 2
    with pytest.raises(QueryBudgetExceeded):
        _consume(ledger)
    again = SqliteBudgetLedger(path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT)
    persisted = again.snapshot()
    assert persisted.remaining == 0
    assert persisted.consumed == 2


def test_reopen_with_different_max_budget_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    _ledger(path, max_budget=2)
    with pytest.raises(ContractError, match="schema"):
        SqliteBudgetLedger(path, max_budget=9, mechanism=MechanismKind.THRESHOLDOUT)


def test_reopen_with_different_mechanism_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    _ledger(path, max_budget=2)
    with pytest.raises(ContractError, match="schema"):
        SqliteBudgetLedger(path, max_budget=2, mechanism=MechanismKind.LADDER)


def test_schema_user_version_mismatch_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    _ledger(path, max_budget=2)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 99")
    conn.commit()
    conn.close()
    with pytest.raises(ContractError, match="schema"):
        _ledger(path, max_budget=2)


def test_non_integer_schema_version_fails_closed_on_reopen_snapshot_transact(
    tmp_path: Path,
) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE budget_state SET schema_version = ? WHERE id = 1", ("abc",))
    conn.commit()
    conn.close()
    with pytest.raises(ContractError, match="schema"):
        _ledger(path, max_budget=2)
    with pytest.raises(ContractError, match="schema"):
        ledger.snapshot()

    def decide(_snap: object) -> object:
        raise AssertionError("transact must fail closed before decide")

    with pytest.raises(ContractError, match="schema"):
        ledger.transact(decide)  # type: ignore[arg-type]


def test_schema_version_column_tamper_fail_closed(tmp_path: Path) -> None:
    """P8: PRAGMA user_version can stay current while the column is corrupted."""
    path = tmp_path / "budget.sqlite"
    _ledger(path, max_budget=2)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE budget_state SET schema_version = 99 WHERE id = 1")
    version_row = conn.execute("PRAGMA user_version").fetchone()
    assert version_row is not None
    assert int(version_row[0]) == BUDGET_SCHEMA_VERSION
    conn.commit()
    conn.close()
    with pytest.raises(ContractError, match="schema"):
        _ledger(path, max_budget=2)


def test_concurrent_over_threshold_queries_do_not_overspend(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path / "budget.sqlite", max_budget=1)

    def attempt(_: int) -> str:
        try:
            _consume(ledger)
            return "ok"
        except QueryBudgetExceeded:
            return "exhausted"

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(attempt, range(8)))
    assert outcomes.count("ok") == 1
    assert outcomes.count("exhausted") == 7
    snap = ledger.snapshot()
    assert snap.remaining == 0
    assert snap.consumed == 1
    assert snap.remaining + snap.consumed == snap.max_budget


def test_max_budget_bool_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="max_budget"):
        SqliteBudgetLedger(
            tmp_path / "budget.sqlite",
            max_budget=True,  # type: ignore[arg-type]
            mechanism=MechanismKind.THRESHOLDOUT,
        )


def test_threshold_gamma_persists_across_below_threshold_queries(
    tmp_path: Path,
) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)
    params = ThresholdoutParams(threshold=10.0, sigma=0.05)
    noise = SeededNoise(seed=42)
    first = submit_adaptive_query(
        ledger=ledger,
        visible_score=0.50,
        holdout_score=0.50,
        thresholdout=params,
        ladder=None,
        noise=noise,
    )
    assert first.kind.value == "visible"
    gamma = ledger.snapshot().threshold_gamma
    assert gamma is not None
    second = submit_adaptive_query(
        ledger=ledger,
        visible_score=0.51,
        holdout_score=0.50,
        thresholdout=params,
        ladder=None,
        noise=noise,
    )
    assert second.kind.value == "visible"
    assert ledger.snapshot().threshold_gamma == gamma
    reopened = SqliteBudgetLedger(
        path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
    )
    assert reopened.snapshot().threshold_gamma == gamma
    spent = submit_adaptive_query(
        ledger=reopened,
        visible_score=0.0,
        holdout_score=1.0,
        thresholdout=ThresholdoutParams(threshold=0.0, sigma=0.05),
        ladder=None,
        noise=noise,
    )
    assert spent.kind.value == "noised_holdout"
    assert reopened.snapshot().threshold_gamma != gamma


def test_budget_db_does_not_store_holdout_text(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=1)
    _consume(ledger)
    raw = path.read_bytes()
    assert b"UNIQUE_HOLDOUT" not in raw
    assert b"case_id" not in raw
    assert BUDGET_SCHEMA_VERSION == 2
