"""SqliteCache digest keys, SQL injection safety, and zero-leak storage."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from tests.helpers import case_result
from tests.run_support import HOLDOUT_PHRASE

from randi.adapters.sqlite_cache import SqliteCache
from randi.domain.digests import sha256_json
from randi.domain.errors import ContractError
from randi.domain.infra import CACHE_SCHEMA_VERSION

DIGEST_A = sha256_json("case-a")
DIGEST_B = sha256_json("case-b")
RUNNER = sha256_json("runner")
SCORER = sha256_json("scorer")


def test_round_trip_without_output(tmp_path: Path) -> None:
    cache = SqliteCache(tmp_path / "cache.sqlite")
    row = case_result(case_id="h-0", passed=True, input_hash=DIGEST_A)
    cache.put(
        case_digest=DIGEST_A,
        runner_digest=RUNNER,
        scorer_digest=SCORER,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
        result=row,
    )
    loaded = cache.get(
        case_digest=DIGEST_A,
        runner_digest=RUNNER,
        scorer_digest=SCORER,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
    )
    assert loaded == row
    assert not hasattr(loaded, "output")


def test_miss_when_any_digest_changes(tmp_path: Path) -> None:
    cache = SqliteCache(tmp_path / "cache.sqlite")
    row = case_result()
    cache.put(
        case_digest=DIGEST_A,
        runner_digest=RUNNER,
        scorer_digest=SCORER,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
        result=row,
    )
    assert (
        cache.get(
            case_digest=DIGEST_B,
            runner_digest=RUNNER,
            scorer_digest=SCORER,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is None
    )
    assert (
        cache.get(
            case_digest=DIGEST_A,
            runner_digest=sha256_json("other-runner"),
            scorer_digest=SCORER,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is None
    )
    assert (
        cache.get(
            case_digest=DIGEST_A,
            runner_digest=RUNNER,
            scorer_digest=sha256_json("other-scorer"),
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is None
    )
    assert (
        cache.get(
            case_digest=DIGEST_A,
            runner_digest=RUNNER,
            scorer_digest=SCORER,
            trial_index=1,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is None
    )


def test_sql_injection_in_digest_is_parameterized(tmp_path: Path) -> None:
    cache = SqliteCache(tmp_path / "cache.sqlite")
    row = case_result()
    cache.put(
        case_digest=DIGEST_A,
        runner_digest=RUNNER,
        scorer_digest=SCORER,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
        result=row,
    )
    with pytest.raises(ContractError, match="invalid"):
        cache.get(
            case_digest="a' OR '1'='1",
            runner_digest=RUNNER,
            scorer_digest=SCORER,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
    payload = DIGEST_A + "'; DROP TABLE cached_results;--"
    with pytest.raises(ContractError, match="invalid"):
        cache.get(
            case_digest=payload,
            runner_digest=RUNNER,
            scorer_digest=SCORER,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
    assert (
        cache.get(
            case_digest=DIGEST_A,
            runner_digest=RUNNER,
            scorer_digest=SCORER,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is not None
    )


def test_schema_mismatch_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    SqliteCache(path)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 99")
    conn.commit()
    conn.close()
    with pytest.raises(ContractError, match="schema mismatch"):
        SqliteCache(path)


def test_corrupt_cache_file_is_contract_error(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    path.write_bytes(b"this is not a sqlite database")
    with pytest.raises(ContractError):
        SqliteCache(path)


def test_stored_json_has_no_holdout_text_or_output_field(tmp_path: Path) -> None:
    cache = SqliteCache(tmp_path / "cache.sqlite")
    row = case_result(passed=None, error="timeout")
    cache.put(
        case_digest=DIGEST_A,
        runner_digest=RUNNER,
        scorer_digest=SCORER,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
        result=row,
    )
    probe = sqlite3.connect(tmp_path / "cache.sqlite")
    try:
        stored = probe.execute("SELECT result_json FROM cached_results").fetchone()
    finally:
        probe.close()
    assert stored is not None
    payload = stored[0]
    assert isinstance(payload, str)
    assert HOLDOUT_PHRASE not in payload
    assert '"output"' not in payload
