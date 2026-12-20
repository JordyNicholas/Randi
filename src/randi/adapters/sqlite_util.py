"""Shared sqlite3 open/close helpers. Errors map to content-free ContractError."""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Generator
from pathlib import Path

from randi.domain.errors import ContractError


@contextlib.contextmanager
def open_sqlite(path: Path, *, what: str) -> Generator[sqlite3.Connection]:
    try:
        conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    except sqlite3.Error as exc:
        raise ContractError(f"cannot open {what}") from exc
    try:
        try:
            _ensure_wal(conn)
        except sqlite3.Error as exc:
            raise ContractError(f"cannot open {what}") from exc
        try:
            yield conn
        except sqlite3.Error as exc:
            raise ContractError(f"cannot use {what}") from exc
    finally:
        with contextlib.suppress(sqlite3.Error):
            conn.close()


def _ensure_wal(conn: sqlite3.Connection) -> None:
    """Set WAL only when the file is not already in WAL.

    ``sqlite3.connect(..., timeout=30)`` keeps the 30s busy timeout.
    Re-running ``PRAGMA journal_mode=WAL`` on every snapshot/transact is
    unnecessary once WAL is active and can contend under multi-process load.
    """
    row = conn.execute("PRAGMA journal_mode").fetchone()
    mode = "" if row is None else str(row[0]).lower()
    if mode != "wal":
        conn.execute("PRAGMA journal_mode=WAL")
