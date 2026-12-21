"""Digest-keyed `ResultCache` using stdlib sqlite3 only (ADR 0007)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from pydantic import ValidationError

from randi.adapters.sqlite_util import open_sqlite, rollback_sqlite
from randi.domain.digests import require_digest
from randi.domain.errors import ContractError
from randi.domain.infra import CACHE_SCHEMA_VERSION
from randi.domain.models import CaseResult
from randi.domain.paths import validate_fs_path

_CREATE_SQL = """
CREATE TABLE IF NOT EXISTS cached_results (
    case_digest TEXT NOT NULL,
    runner_digest TEXT NOT NULL,
    scorer_digest TEXT NOT NULL,
    trial_index INTEGER NOT NULL,
    schema_version INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    PRIMARY KEY (
        case_digest, runner_digest, scorer_digest, trial_index, schema_version
    )
);
"""


class SqliteCache:
    def __init__(self, path: Path) -> None:
        self._path = validate_fs_path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with open_sqlite(self._path, what="result cache") as conn:
            try:
                version_row = conn.execute("PRAGMA user_version").fetchone()
                if version_row is None:
                    raise ContractError("cache schema mismatch")
                user_version = int(version_row[0])
                if user_version not in (0, CACHE_SCHEMA_VERSION):
                    raise ContractError("cache schema mismatch")
                conn.executescript(_CREATE_SQL)
                conn.execute(f"PRAGMA user_version = {CACHE_SCHEMA_VERSION}")
                conn.commit()
            except sqlite3.Error as exc:
                raise ContractError("cannot initialize result cache") from exc

    def get(
        self,
        *,
        case_digest: str,
        runner_digest: str,
        scorer_digest: str,
        trial_index: int,
        schema_version: int,
    ) -> CaseResult | None:
        _validate_key(
            case_digest=case_digest,
            runner_digest=runner_digest,
            scorer_digest=scorer_digest,
            trial_index=trial_index,
            schema_version=schema_version,
        )
        with self._lock, open_sqlite(self._path, what="result cache") as conn:
            try:
                row = conn.execute(
                    """
                        SELECT result_json FROM cached_results
                        WHERE case_digest = ?
                          AND runner_digest = ?
                          AND scorer_digest = ?
                          AND trial_index = ?
                          AND schema_version = ?
                        """,
                    (
                        case_digest,
                        runner_digest,
                        scorer_digest,
                        trial_index,
                        schema_version,
                    ),
                ).fetchone()
            except sqlite3.Error as exc:
                raise ContractError("cannot read cache") from exc
        if row is None:
            return None
        payload = row[0]
        if not isinstance(payload, str):
            raise ContractError("cached result is invalid")
        try:
            return CaseResult.model_validate_json(payload)
        except ValidationError as exc:
            raise ContractError("cached result is invalid") from exc

    def put(
        self,
        *,
        case_digest: str,
        runner_digest: str,
        scorer_digest: str,
        trial_index: int,
        schema_version: int,
        result: CaseResult,
    ) -> None:
        _validate_key(
            case_digest=case_digest,
            runner_digest=runner_digest,
            scorer_digest=scorer_digest,
            trial_index=trial_index,
            schema_version=schema_version,
        )
        payload = result.model_dump_json()
        with self._lock, open_sqlite(self._path, what="result cache") as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                        INSERT OR REPLACE INTO cached_results (
                            case_digest, runner_digest, scorer_digest,
                            trial_index, schema_version, result_json
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                    (
                        case_digest,
                        runner_digest,
                        scorer_digest,
                        trial_index,
                        schema_version,
                        payload,
                    ),
                )
                conn.commit()
            except sqlite3.Error as exc:
                rollback_sqlite(conn)
                raise ContractError("cannot write cache") from exc
            except Exception:
                rollback_sqlite(conn)
                raise


class NullCache:
    def get(
        self,
        *,
        case_digest: str,
        runner_digest: str,
        scorer_digest: str,
        trial_index: int,
        schema_version: int,
    ) -> CaseResult | None:
        _ = (
            case_digest,
            runner_digest,
            scorer_digest,
            trial_index,
            schema_version,
        )
        return None

    def put(
        self,
        *,
        case_digest: str,
        runner_digest: str,
        scorer_digest: str,
        trial_index: int,
        schema_version: int,
        result: CaseResult,
    ) -> None:
        _ = (
            case_digest,
            runner_digest,
            scorer_digest,
            trial_index,
            schema_version,
            result,
        )
        return None


def _validate_key(
    *,
    case_digest: str,
    runner_digest: str,
    scorer_digest: str,
    trial_index: int,
    schema_version: int,
) -> None:
    require_digest(case_digest, what="case_digest")
    require_digest(runner_digest, what="runner_digest")
    require_digest(scorer_digest, what="scorer_digest")
    if trial_index < 0:
        raise ContractError("invalid trial_index")
    if schema_version != CACHE_SCHEMA_VERSION:
        raise ContractError("cache schema mismatch")
