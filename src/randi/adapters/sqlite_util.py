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
    with contextlib.closing(conn):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error as exc:
            raise ContractError(f"cannot open {what}") from exc
        try:
            yield conn
        except sqlite3.Error as exc:
            raise ContractError(f"cannot use {what}") from exc
