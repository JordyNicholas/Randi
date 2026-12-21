"""Shared sqlite3 open/close helpers. Errors map to content-free ContractError."""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Generator
from pathlib import Path

from randi.domain.errors import ContractError

SQLITE_BUSY_TIMEOUT_MS = 5000
SQLITE_CONNECT_TIMEOUT_S = SQLITE_BUSY_TIMEOUT_MS / 1000.0


@contextlib.contextmanager
def open_sqlite(path: Path, *, what: str) -> Generator[sqlite3.Connection]:
    try:
        conn = sqlite3.connect(
            path, timeout=SQLITE_CONNECT_TIMEOUT_S, isolation_level=None
        )
    except sqlite3.Error as exc:
        raise ContractError(f"cannot open {what}") from exc
    try:
        try:
            _prepare_connection(conn)
        except sqlite3.Error as exc:
            raise ContractError(f"cannot open {what}") from exc
        try:
            yield conn
        except sqlite3.Error as exc:
            raise ContractError(f"cannot use {what}") from exc
    finally:
        with contextlib.suppress(sqlite3.Error):
            conn.close()


def rollback_sqlite(conn: sqlite3.Connection) -> None:
    try:
        conn.rollback()
    except sqlite3.Error:
        return


def _prepare_connection(conn: sqlite3.Connection) -> None:
    """WAL once if needed; always set a 5s busy timeout (ADR 0015)."""
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    row = conn.execute("PRAGMA journal_mode").fetchone()
    mode = "" if row is None else str(row[0]).lower()
    if mode != "wal":
        conn.execute("PRAGMA journal_mode=WAL")
