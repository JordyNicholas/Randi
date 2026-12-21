"""JSONL `HoldoutVault` with a fail-closed SQLite query counter (ADR 0007)."""

from __future__ import annotations

import hmac
import json
import sqlite3
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from randi.adapters.sqlite_util import open_sqlite
from randi.domain.errors import ContractError, QueryBudgetExceeded
from randi.domain.paths import read_text_limited, validate_fs_path
from randi.domain.sealed import SealedCase

_INIT_SQL = """
CREATE TABLE IF NOT EXISTS query_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    query_count INTEGER NOT NULL CHECK (query_count >= 0)
);
INSERT OR IGNORE INTO query_state (id, query_count) VALUES (1, 0);
"""


def load_sealed_jsonl(path: Path) -> tuple[SealedCase, ...]:
    """Load sealed vault cases. Errors never include row payloads."""
    text = read_text_limited(validate_fs_path(path), what="vault")
    rows: list[SealedCase] = []
    seen: set[str] = set()
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            payload: object = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ContractError(f"vault row {line_no} is invalid") from exc
        except RecursionError as exc:
            raise ContractError(f"vault row {line_no} is invalid") from exc
        if not isinstance(payload, dict):
            raise ContractError(f"vault row {line_no} is invalid")
        data = cast(dict[str, object], payload)
        try:
            case = SealedCase.model_validate(data)
        except (ValidationError, ValueError) as exc:
            raise ContractError(f"vault row {line_no} is invalid") from exc
        if case.case_id in seen:
            raise ContractError("vault contains duplicate case identifiers")
        seen.add(case.case_id)
        rows.append(case)
    if not rows:
        raise ContractError("vault has no cases")
    return tuple(rows)


class JsonlHoldoutVault:
    def __init__(
        self,
        cases_path: Path,
        state_path: Path,
        *,
        max_queries: int | None = None,
        read_only: bool = False,
    ) -> None:
        if max_queries is not None and max_queries < 1:
            raise ContractError("max_queries must be >= 1 when set")
        self._cases_path = validate_fs_path(cases_path)
        self._state_path = validate_fs_path(state_path)
        self._max_queries = max_queries
        self._read_only = read_only
        self._init_state()

    def load_cases(self) -> tuple[SealedCase, ...]:
        return load_sealed_jsonl(self._cases_path)

    def case_digest(self, case: SealedCase) -> str:
        return case.digest()

    def verify_digest(self, case: SealedCase, digest: str) -> bool:
        expected = self.case_digest(case)
        if len(expected) != len(digest):
            return False
        return hmac.compare_digest(expected, digest)

    def query_count(self) -> int:
        with open_sqlite(self._state_path, what="query state") as conn:
            try:
                row = conn.execute(
                    "SELECT query_count FROM query_state WHERE id = 1"
                ).fetchone()
            except sqlite3.Error as exc:
                raise ContractError("cannot read query state") from exc
        if row is None:
            raise ContractError("query state is missing")
        return int(row[0])

    def consume_query(self) -> int:
        if self._read_only:
            raise ContractError("epoch is retired and read-only")
        with open_sqlite(self._state_path, what="query state") as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT query_count, epoch_id FROM query_state WHERE id = 1"
                ).fetchone()
                if row is None:
                    raise ContractError("query state is missing")
                count = int(row[0])
                epoch_id = int(row[1])
                if self._max_queries is not None and count >= self._max_queries:
                    conn.rollback()
                    raise QueryBudgetExceeded("holdout query budget exceeded")
                count += 1
                conn.execute(
                    "UPDATE query_state SET query_count = ? WHERE id = 1",
                    (count,),
                )
                conn.execute(
                    """
                    INSERT INTO query_epochs (epoch_id, query_count)
                    VALUES (?, ?)
                    ON CONFLICT(epoch_id) DO UPDATE SET
                        query_count = excluded.query_count
                    """,
                    (epoch_id, count),
                )
                conn.commit()
                return count
            except QueryBudgetExceeded:
                raise
            except ContractError:
                raise
            except sqlite3.Error as exc:
                raise ContractError("cannot update query state") from exc

    def active_epoch_id(self) -> int:
        with open_sqlite(self._state_path, what="query state") as conn:
            try:
                row = conn.execute(
                    "SELECT epoch_id FROM query_state WHERE id = 1"
                ).fetchone()
            except sqlite3.Error as exc:
                raise ContractError("cannot read query state") from exc
        if row is None:
            raise ContractError("query state is missing")
        return int(row[0])

    def query_counts_by_epoch(self) -> dict[int, int]:
        with open_sqlite(self._state_path, what="query state") as conn:
            try:
                rows = conn.execute(
                    "SELECT epoch_id, query_count FROM query_epochs ORDER BY epoch_id"
                ).fetchall()
            except sqlite3.Error as exc:
                raise ContractError("cannot read query state") from exc
        return {int(row[0]): int(row[1]) for row in rows}

    def start_next_epoch(self) -> int:
        """Freeze the active epoch counter and start a fresh isolated epoch."""
        if self._read_only:
            raise ContractError("epoch is retired and read-only")
        with open_sqlite(self._state_path, what="query state") as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT epoch_id, query_count FROM query_state WHERE id = 1"
                ).fetchone()
                if row is None:
                    raise ContractError("query state is missing")
                current = int(row[0])
                count = int(row[1])
                conn.execute(
                    """
                    INSERT INTO query_epochs (epoch_id, query_count)
                    VALUES (?, ?)
                    ON CONFLICT(epoch_id) DO UPDATE SET
                        query_count = excluded.query_count
                    """,
                    (current, count),
                )
                nxt = current + 1
                conn.execute(
                    "INSERT INTO query_epochs (epoch_id, query_count) VALUES (?, 0)",
                    (nxt,),
                )
                conn.execute(
                    "UPDATE query_state SET epoch_id = ?, query_count = 0 WHERE id = 1",
                    (nxt,),
                )
                conn.commit()
                return nxt
            except ContractError:
                raise
            except sqlite3.Error as exc:
                raise ContractError("cannot update query state") from exc

    def _init_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        with open_sqlite(self._state_path, what="query state") as conn:
            try:
                conn.executescript(_INIT_SQL)
                _migrate_query_epochs(conn)
                conn.commit()
            except sqlite3.Error as exc:
                raise ContractError("cannot initialize query state") from exc


def _migrate_query_epochs(conn: sqlite3.Connection) -> None:
    info = conn.execute("PRAGMA table_info(query_state)").fetchall()
    names = [str(row[1]) for row in info]
    if names and "epoch_id" not in names:
        conn.execute(
            "ALTER TABLE query_state ADD COLUMN epoch_id INTEGER NOT NULL DEFAULT 1"
        )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS query_epochs (
            epoch_id INTEGER PRIMARY KEY CHECK (epoch_id >= 1),
            query_count INTEGER NOT NULL CHECK (query_count >= 0)
        )
        """
    )
    row = conn.execute(
        "SELECT epoch_id, query_count FROM query_state WHERE id = 1"
    ).fetchone()
    if row is None:
        return
    conn.execute(
        "INSERT OR IGNORE INTO query_epochs (epoch_id, query_count) VALUES (?, ?)",
        (int(row[0]), int(row[1])),
    )
