"""Atomic SQLite adaptive-holdout budget ledger (ADR 0009)."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from randi.adapters.sqlite_util import open_sqlite, rollback_sqlite
from randi.domain.adaptive import (
    BudgetSnapshot,
    MechanismKind,
    ReleaseDecision,
    ReleaseKind,
)
from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.infra import BUDGET_SCHEMA_VERSION, BUDGET_SCHEMA_VERSION_V2
from randi.domain.paths import validate_fs_path

_CREATE_STATE_SQL = """
CREATE TABLE IF NOT EXISTS budget_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    remaining INTEGER NOT NULL CHECK (remaining >= 0),
    consumed INTEGER NOT NULL CHECK (consumed >= 0),
    max_budget INTEGER NOT NULL CHECK (max_budget >= 1),
    r_best REAL,
    mechanism TEXT NOT NULL,
    last_kind TEXT,
    last_released_score REAL,
    last_improved INTEGER,
    threshold_gamma REAL,
    schema_version INTEGER NOT NULL,
    epoch_id INTEGER NOT NULL DEFAULT 1 CHECK (epoch_id >= 1),
    CHECK (remaining + consumed = max_budget)
)
"""

_CREATE_ARCHIVE_SQL = """
CREATE TABLE IF NOT EXISTS budget_epoch_archive (
    epoch_id INTEGER PRIMARY KEY CHECK (epoch_id >= 1),
    remaining INTEGER NOT NULL CHECK (remaining >= 0),
    consumed INTEGER NOT NULL CHECK (consumed >= 0),
    max_budget INTEGER NOT NULL CHECK (max_budget >= 1),
    r_best REAL,
    mechanism TEXT NOT NULL,
    last_kind TEXT,
    last_released_score REAL,
    last_improved INTEGER,
    threshold_gamma REAL,
    schema_version INTEGER NOT NULL
)
"""

_SELECT_SQL = """
SELECT remaining, consumed, max_budget, r_best, mechanism,
       last_kind, last_released_score, last_improved, threshold_gamma,
       schema_version, epoch_id
FROM budget_state WHERE id = 1
"""


class SqliteBudgetLedger:
    def __init__(
        self,
        path: Path,
        *,
        max_budget: int,
        mechanism: MechanismKind,
    ) -> None:
        if isinstance(max_budget, bool) or max_budget < 1:
            raise ContractError("max_budget must be >= 1")
        self._path = validate_fs_path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._mechanism = mechanism
        self._max_budget = max_budget
        self._lock = threading.Lock()
        self._init_state()

    def snapshot(self) -> BudgetSnapshot:
        with self._lock, open_sqlite(self._path, what="budget") as conn:
            try:
                row = conn.execute(_SELECT_SQL).fetchone()
            except sqlite3.Error as exc:
                raise ContractError("cannot read budget") from exc
        return self._row_to_snapshot(row)

    def transact(
        self,
        decide: Callable[[BudgetSnapshot], ReleaseDecision],
    ) -> ReleaseDecision:
        with self._lock, open_sqlite(self._path, what="budget") as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(_SELECT_SQL).fetchone()
                state = self._row_to_snapshot(row)
                decision = decide(state)
                self._assert_monotonic(state, decision)
                improved_int: int | None
                if decision.improved is None:
                    improved_int = None
                else:
                    improved_int = 1 if decision.improved else 0
                conn.execute(
                    """
                        UPDATE budget_state SET
                            remaining = ?,
                            consumed = ?,
                            r_best = ?,
                            last_kind = ?,
                            last_released_score = ?,
                            last_improved = ?,
                            threshold_gamma = ?
                        WHERE id = 1
                        """,
                    (
                        decision.budget_remaining,
                        decision.next_consumed,
                        decision.next_r_best,
                        decision.kind.value,
                        decision.released_score,
                        improved_int,
                        decision.next_threshold_gamma,
                    ),
                )
                conn.commit()
                return decision
            except QueryBudgetExceeded:
                rollback_sqlite(conn)
                raise
            except ContractError:
                rollback_sqlite(conn)
                raise
            except sqlite3.Error as exc:
                rollback_sqlite(conn)
                raise ContractError("cannot update budget") from exc
            except Exception:
                rollback_sqlite(conn)
                raise

    def archive_and_reset(self) -> int:
        """Retire the active epoch's budget and start a fresh isolated epoch."""
        with self._lock, open_sqlite(self._path, what="budget") as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(_SELECT_SQL).fetchone()
                state = self._row_to_snapshot(row)
                conn.execute(
                    """
                        INSERT INTO budget_epoch_archive (
                            epoch_id, remaining, consumed, max_budget, r_best,
                            mechanism, last_kind, last_released_score,
                            last_improved, threshold_gamma, schema_version
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                    (
                        state.epoch_id,
                        state.remaining,
                        state.consumed,
                        state.max_budget,
                        state.r_best,
                        state.mechanism.value,
                        None if state.last_kind is None else state.last_kind.value,
                        state.last_released_score,
                        None
                        if state.last_improved is None
                        else (1 if state.last_improved else 0),
                        state.threshold_gamma,
                        BUDGET_SCHEMA_VERSION,
                    ),
                )
                next_epoch = state.epoch_id + 1
                conn.execute(
                    """
                        UPDATE budget_state SET
                            remaining = ?,
                            consumed = 0,
                            r_best = NULL,
                            last_kind = NULL,
                            last_released_score = NULL,
                            last_improved = NULL,
                            threshold_gamma = NULL,
                            epoch_id = ?
                        WHERE id = 1
                        """,
                    (state.max_budget, next_epoch),
                )
                conn.commit()
                return next_epoch
            except ContractError:
                rollback_sqlite(conn)
                raise
            except sqlite3.Error as exc:
                rollback_sqlite(conn)
                raise ContractError("cannot update budget") from exc
            except Exception:
                rollback_sqlite(conn)
                raise

    def consumption_by_epoch(self) -> dict[int, int]:
        """Return consumed units per epoch, including retired archive rows."""
        with self._lock, open_sqlite(self._path, what="budget") as conn:
            try:
                active = conn.execute(
                    "SELECT epoch_id, consumed FROM budget_state WHERE id = 1"
                ).fetchone()
                archived = conn.execute(
                    "SELECT epoch_id, consumed FROM budget_epoch_archive"
                ).fetchall()
            except sqlite3.Error as exc:
                raise ContractError("cannot read budget") from exc
        out: dict[int, int] = {}
        if active is not None:
            out[_as_int(active[0])] = _as_int(active[1])
        for row in archived:
            out[_as_int(row[0])] = _as_int(row[1])
        return out

    def _init_state(self) -> None:
        with open_sqlite(self._path, what="budget") as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                version_row = conn.execute("PRAGMA user_version").fetchone()
                if version_row is None:
                    raise ContractError("budget schema mismatch")
                user_version = int(version_row[0])
                if user_version not in (
                    0,
                    BUDGET_SCHEMA_VERSION_V2,
                    BUDGET_SCHEMA_VERSION,
                ):
                    raise ContractError("budget schema mismatch")
                conn.execute(_CREATE_STATE_SQL)
                conn.execute(_CREATE_ARCHIVE_SQL)
                _ensure_epoch_column(conn)
                existing = conn.execute(_SELECT_SQL).fetchone()
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO budget_state (
                            id, remaining, consumed, max_budget, r_best,
                            mechanism, last_kind, last_released_score,
                            last_improved, threshold_gamma, schema_version,
                            epoch_id
                        ) VALUES (1, ?, 0, ?, NULL, ?, NULL, NULL, NULL, NULL, ?, 1)
                        """,
                        (
                            self._max_budget,
                            self._max_budget,
                            self._mechanism.value,
                            BUDGET_SCHEMA_VERSION,
                        ),
                    )
                else:
                    snap = self._row_to_snapshot(existing)
                    if snap.max_budget != self._max_budget:
                        raise ContractError("budget schema mismatch")
                    if snap.mechanism is not self._mechanism:
                        raise ContractError("budget schema mismatch")
                conn.execute(f"PRAGMA user_version = {BUDGET_SCHEMA_VERSION}")
                conn.commit()
            except ContractError:
                rollback_sqlite(conn)
                raise
            except sqlite3.Error as exc:
                rollback_sqlite(conn)
                raise ContractError("cannot initialize budget") from exc
            except Exception:
                rollback_sqlite(conn)
                raise

    def _row_to_snapshot(self, row: object) -> BudgetSnapshot:
        if row is None or not isinstance(row, tuple):
            raise ContractError("budget state is missing")
        cells = cast(tuple[object, ...], row)
        if len(cells) != 11:
            raise ContractError("budget state is missing")
        remaining = cells[0]
        consumed = cells[1]
        max_budget = cells[2]
        r_best = cells[3]
        mechanism = cells[4]
        last_kind = cells[5]
        last_score = cells[6]
        last_improved = cells[7]
        threshold_gamma = cells[8]
        persisted_schema = cells[9]
        epoch_id = cells[10]
        if _as_int(persisted_schema) != BUDGET_SCHEMA_VERSION:
            raise ContractError("budget schema mismatch")
        try:
            kind = ReleaseKind(str(last_kind)) if last_kind is not None else None
            improved = None if last_improved is None else bool(_as_int(last_improved))
            return BudgetSnapshot(
                remaining=_as_int(remaining),
                consumed=_as_int(consumed),
                max_budget=_as_int(max_budget),
                r_best=None if r_best is None else _as_float(r_best),
                mechanism=MechanismKind(str(mechanism)),
                last_kind=kind,
                last_released_score=(
                    None if last_score is None else _as_float(last_score)
                ),
                last_improved=improved,
                threshold_gamma=(
                    None if threshold_gamma is None else _as_float(threshold_gamma)
                ),
                epoch_id=_as_int(epoch_id),
            )
        except (TypeError, ValueError, ValidationError) as exc:
            raise ContractError("budget schema mismatch") from exc

    def _assert_monotonic(
        self, state: BudgetSnapshot, decision: ReleaseDecision
    ) -> None:
        consume = decision.budget_consumed_this_query
        if consume not in (0, 1):
            raise ContractError("invalid budget mutation")
        if decision.budget_remaining != state.remaining - consume:
            raise ContractError("invalid budget mutation")
        if decision.next_consumed != state.consumed + consume:
            raise ContractError("invalid budget mutation")
        if decision.budget_remaining + decision.next_consumed != state.max_budget:
            raise ContractError("invalid budget mutation")
        if decision.budget_remaining > state.remaining:
            raise ContractError("invalid budget mutation")
        if decision.next_consumed < state.consumed:
            raise ContractError("invalid budget mutation")
        if decision.mechanism is not state.mechanism:
            raise ContractError("budget mechanism mismatch")


def _ensure_epoch_column(conn: sqlite3.Connection) -> None:
    info = conn.execute("PRAGMA table_info(budget_state)").fetchall()
    names = [str(row[1]) for row in info]
    if names and "epoch_id" not in names:
        conn.execute(
            "ALTER TABLE budget_state ADD COLUMN epoch_id INTEGER NOT NULL DEFAULT 1"
        )
    conn.execute(
        "UPDATE budget_state SET schema_version = ? WHERE schema_version = ?",
        (BUDGET_SCHEMA_VERSION, BUDGET_SCHEMA_VERSION_V2),
    )


_rollback = rollback_sqlite


def _as_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError("budget schema mismatch")
    return value


def _as_float(value: object) -> float:
    if isinstance(value, bool):
        raise ContractError("budget schema mismatch")
    if isinstance(value, int):
        return float(value)
    if isinstance(value, float):
        return value
    raise ContractError("budget schema mismatch")
