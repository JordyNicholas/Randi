"""WAL is configured once; busy timeout is 5s. No holdout text."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from tests.helpers import case_result

from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.adapters.sqlite_cache import SqliteCache
from randi.adapters.sqlite_util import SQLITE_BUSY_TIMEOUT_MS, open_sqlite
from randi.domain.adaptive import MechanismKind
from randi.domain.digests import sha256_json
from randi.domain.errors import ContractError
from randi.domain.infra import CACHE_SCHEMA_VERSION


def test_delete_mode_db_is_upgraded_to_wal_then_stays_wal(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        conn.close()
    SqliteBudgetLedger(path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT)
    probe = sqlite3.connect(path)
    try:
        first = probe.execute("PRAGMA journal_mode").fetchone()
        assert first is not None
        assert str(first[0]).lower() == "wal"
    finally:
        probe.close()
    SqliteBudgetLedger(
        path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
    ).snapshot()
    probe = sqlite3.connect(path)
    try:
        again = probe.execute("PRAGMA journal_mode").fetchone()
        assert again is not None
        assert str(again[0]).lower() == "wal"
    finally:
        probe.close()


def test_open_sqlite_keeps_wal_and_busy_timeout(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    with open_sqlite(path, what="cache") as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        timeout = conn.execute("PRAGMA busy_timeout").fetchone()
    assert mode is not None
    assert str(mode[0]).lower() == "wal"
    assert timeout is not None
    assert int(timeout[0]) == 5000


def test_open_sqlite_maps_directory_to_contract_error(tmp_path: Path) -> None:
    folder = tmp_path / "not-a-db"
    folder.mkdir()
    with (
        pytest.raises(ContractError, match="cannot open"),
        open_sqlite(folder, what="budget"),
    ):
        pass


def test_open_sqlite_maps_execute_error_to_cannot_use(tmp_path: Path) -> None:
    path = tmp_path / "ok.sqlite"
    with (
        pytest.raises(ContractError, match="cannot use"),
        open_sqlite(path, what="cache") as conn,
    ):
        conn.execute("THIS IS NOT VALID SQL")


def test_concurrent_cache_puts_keep_wal_and_busy_timeout(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    cache = SqliteCache(path)
    runner = sha256_json("runner")
    scorer = sha256_json("scorer")

    def write(index: int) -> None:
        cache.put(
            case_digest=sha256_json(f"case-{index}"),
            runner_digest=runner,
            scorer_digest=scorer,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
            result=case_result(case_id=f"h-{index}", passed=True),
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(16)))
    loaded = cache.get(
        case_digest=sha256_json("case-0"),
        runner_digest=runner,
        scorer_digest=scorer,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
    )
    assert loaded is not None
    assert loaded.passed is True
    with open_sqlite(path, what="cache") as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        timeout = conn.execute("PRAGMA busy_timeout").fetchone()
    assert mode is not None
    assert str(mode[0]).lower() == "wal"
    assert timeout is not None
    assert int(timeout[0]) == SQLITE_BUSY_TIMEOUT_MS
    SqliteBudgetLedger(
        tmp_path / "budget.sqlite", max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
    ).snapshot()
