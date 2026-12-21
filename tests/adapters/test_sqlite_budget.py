"""Atomic SQLite budget ledger: monotonic, fail-closed, no races."""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.application.adaptive_query import submit_adaptive_query
from randi.domain.adaptive import MechanismKind, ThresholdoutParams
from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.infra import BUDGET_SCHEMA_VERSION
from randi.domain.noise import SeededNoise


@contextlib.contextmanager
def _connect(path: Path) -> Generator[sqlite3.Connection]:
    conn = sqlite3.connect(path)
    try:
        yield conn
    finally:
        conn.close()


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
    with _connect(path) as conn:
        conn.execute("PRAGMA user_version = 99")
        conn.commit()
    with pytest.raises(ContractError, match="schema"):
        _ledger(path, max_budget=2)


def test_non_integer_schema_version_fails_closed_on_reopen_snapshot_transact(
    tmp_path: Path,
) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)
    with _connect(path) as conn:
        conn.execute(
            "UPDATE budget_state SET schema_version = ? WHERE id = 1",
            ("abc",),
        )
        conn.commit()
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
    with _connect(path) as conn:
        conn.execute("UPDATE budget_state SET schema_version = 99 WHERE id = 1")
        version_row = conn.execute("PRAGMA user_version").fetchone()
        assert version_row is not None
        assert int(version_row[0]) == BUDGET_SCHEMA_VERSION
        conn.commit()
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
    assert BUDGET_SCHEMA_VERSION == 3


def test_deleted_budget_row_fails_closed_on_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)
    with _connect(path) as conn:
        conn.execute("DELETE FROM budget_state")
        conn.commit()
    with pytest.raises(ContractError, match="missing"):
        ledger.snapshot()


def test_invalid_last_kind_and_score_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)
    with _connect(path) as conn:
        conn.execute("UPDATE budget_state SET last_kind = ?", ("not-a-kind",))
        conn.commit()
    with pytest.raises(ContractError, match="schema"):
        ledger.snapshot()
    with _connect(path) as conn:
        conn.execute(
            "UPDATE budget_state SET last_kind = NULL, last_released_score = ?",
            ("abc",),
        )
        conn.commit()
    with pytest.raises(ContractError, match="schema"):
        ledger.snapshot()


def test_transact_rejects_invalid_budget_mutation(tmp_path: Path) -> None:
    from randi.domain.adaptive import BudgetSnapshot, ReleaseDecision, ReleaseKind

    ledger = _ledger(tmp_path / "budget.sqlite", max_budget=2)

    def decide(state: BudgetSnapshot) -> ReleaseDecision:
        return ReleaseDecision(
            kind=ReleaseKind.VISIBLE,
            budget_remaining=state.remaining,
            budget_consumed_this_query=1,
            mechanism=state.mechanism,
            next_consumed=state.consumed,
        )

    with pytest.raises(ContractError, match="invalid budget"):
        ledger.transact(decide)


def test_transact_rejects_wrong_next_consumed_and_mechanism(tmp_path: Path) -> None:
    from randi.domain.adaptive import BudgetSnapshot, ReleaseDecision, ReleaseKind

    ledger = _ledger(tmp_path / "budget.sqlite", max_budget=2)

    def wrong_consumed(state: BudgetSnapshot) -> ReleaseDecision:
        return ReleaseDecision(
            kind=ReleaseKind.VISIBLE,
            budget_remaining=state.remaining,
            budget_consumed_this_query=0,
            mechanism=state.mechanism,
            next_consumed=state.consumed + 1,
        )

    with pytest.raises(ContractError, match="invalid budget"):
        ledger.transact(wrong_consumed)

    def wrong_mechanism(state: BudgetSnapshot) -> ReleaseDecision:
        return ReleaseDecision(
            kind=ReleaseKind.VISIBLE,
            budget_remaining=state.remaining,
            budget_consumed_this_query=0,
            mechanism=MechanismKind.LADDER,
            next_consumed=state.consumed,
        )

    with pytest.raises(ContractError, match="mechanism"):
        ledger.transact(wrong_mechanism)


def test_snapshot_maps_sqlite_error_when_table_dropped(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)
    with _connect(path) as conn:
        conn.execute("DROP TABLE budget_state")
        conn.commit()
    with pytest.raises(ContractError, match="cannot read"):
        ledger.snapshot()


def test_transact_reraises_non_sqlite_exceptions(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path / "budget.sqlite", max_budget=2)

    def boom(_state: object) -> object:
        raise RuntimeError("decide failed")

    with pytest.raises(RuntimeError, match="decide failed"):
        ledger.transact(boom)  # type: ignore[arg-type]


def test_transact_maps_sqlite_error_after_drop(tmp_path: Path) -> None:
    from randi.domain.adaptive import BudgetSnapshot, ReleaseDecision, ReleaseKind

    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=2)

    def drop_then_ok(state: BudgetSnapshot) -> ReleaseDecision:
        with _connect(path) as conn:
            conn.execute("DROP TABLE budget_state")
            conn.commit()
        return ReleaseDecision(
            kind=ReleaseKind.VISIBLE,
            budget_remaining=state.remaining,
            budget_consumed_this_query=0,
            mechanism=state.mechanism,
            next_consumed=state.consumed,
        )

    with pytest.raises(ContractError, match="cannot update"):
        ledger.transact(drop_then_ok)


def test_as_float_rejects_bool_and_accepts_int() -> None:
    from randi.adapters.sqlite_budget import _as_float, _rollback  # type: ignore[reportPrivateUsage]

    assert _as_float(3) == 3.0
    with pytest.raises(ContractError, match="schema"):
        _as_float(True)
    with pytest.raises(ContractError, match="schema"):
        _as_float("1.5")

    class BoomConn:
        def rollback(self) -> None:
            raise sqlite3.Error("already closed")

    _rollback(BoomConn())  # type: ignore[arg-type]


def test_snapshot_defaults_to_epoch_one(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path / "budget.sqlite", max_budget=4)
    assert ledger.snapshot().epoch_id == 1
    assert ledger.consumption_by_epoch() == {1: 0}


def test_archive_and_reset_isolates_fresh_epoch(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    ledger = _ledger(path, max_budget=3)
    _consume(ledger)
    assert ledger.snapshot().consumed == 1
    nxt = ledger.archive_and_reset()
    assert nxt == 2
    snap = ledger.snapshot()
    assert snap.epoch_id == 2
    assert snap.consumed == 0
    assert snap.remaining == 3
    counts = ledger.consumption_by_epoch()
    assert counts[1] == 1
    assert counts[2] == 0
    reopened = SqliteBudgetLedger(
        path, max_budget=3, mechanism=MechanismKind.THRESHOLDOUT
    )
    assert reopened.snapshot().epoch_id == 2
    assert reopened.consumption_by_epoch()[1] == 1


def test_v2_budget_db_migrates_as_epoch_one(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    with _connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE budget_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                remaining INTEGER NOT NULL,
                consumed INTEGER NOT NULL,
                max_budget INTEGER NOT NULL,
                r_best REAL,
                mechanism TEXT NOT NULL,
                last_kind TEXT,
                last_released_score REAL,
                last_improved INTEGER,
                threshold_gamma REAL,
                schema_version INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO budget_state (
                id, remaining, consumed, max_budget, r_best, mechanism,
                last_kind, last_released_score, last_improved, threshold_gamma,
                schema_version
            ) VALUES (1, 1, 1, 2, NULL, 'thresholdout', NULL, NULL, NULL, NULL, 2)
            """
        )
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
    ledger = SqliteBudgetLedger(
        path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
    )
    snap = ledger.snapshot()
    assert snap.epoch_id == 1
    assert snap.consumed == 1
    assert snap.remaining == 1
    assert snap.schema_version == 1
