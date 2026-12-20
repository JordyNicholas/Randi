"""CI-safe scale and permission-guard tests. No tight wall-clock assertions."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest
from tests.helpers import case_result
from tests.qa.support import HMAC_KEY, HOLDOUT_PLAINTEXT, assert_zero_leak
from tests.run_support import write_vault

from randi.adapters.jsonl import JsonlSource
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import MechanismKind
from randi.domain.errors import ContractError
from randi.domain.fingerprints import build_vault_fingerprints, matched_splits
from randi.domain.models import Policy
from randi.domain.paths import MAX_INPUT_BYTES, MAX_TOKENS_PER_TEXT

KEY = HMAC_KEY.encode("utf-8")


def test_20k_token_fingerprinting_completes() -> None:
    text = " ".join(f"tok{index:05d}" for index in range(MAX_TOKENS_PER_TEXT))
    vault = "tok00000 tok00001 tok00002 tok00003 tok00004"
    fps = build_vault_fingerprints((("holdout", vault),), KEY, shingle_size=5)
    hits = matched_splits(fps, KEY, text)
    assert hits == ("holdout",)


def test_near_cap_policy_and_jsonl_load(tmp_path: Path) -> None:
    policy_path = tmp_path / "gate.toml"
    prefix = b"delta_min = 0.0\n# "
    padding = MAX_INPUT_BYTES - len(prefix) - 1
    policy_path.write_bytes(prefix + b"x" * padding)
    policy = Policy.load(policy_path)
    assert policy.delta_min == 0.0

    row = case_result(case_id="alpha", variant="baseline").model_dump_json()
    jsonl = tmp_path / "near.jsonl"
    filler = MAX_INPUT_BYTES - len(row.encode("utf-8")) - 2
    jsonl.write_bytes(row.encode("utf-8") + b"\n" + b" " * max(0, filler))
    loaded = JsonlSource(jsonl, variant="baseline").load()
    assert loaded[0].case_id == "alpha"


def test_sqlite_locked_timeout_maps_to_content_free_contract_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "budget.sqlite"
    SqliteBudgetLedger(path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT)
    real_connect = sqlite3.connect

    def connect_short_timeout(
        database: object,
        *args: object,
        **kwargs: object,
    ) -> sqlite3.Connection:
        kwargs["timeout"] = 0.2
        return real_connect(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(sqlite3, "connect", connect_short_timeout)
    locker = sqlite3.connect(path, timeout=0.2)
    try:
        locker.execute("BEGIN EXCLUSIVE")
        with pytest.raises(ContractError) as exc_info:
            SqliteBudgetLedger(
                path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
            ).snapshot()
        message = str(exc_info.value)
        assert_zero_leak(message)
        assert HOLDOUT_PLAINTEXT not in message
        assert "Traceback" not in message
        assert "locked" not in message.lower()
    finally:
        locker.rollback()
        locker.close()


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses file mode bits")
def test_unwritable_db_path_fails_closed_when_not_root(tmp_path: Path) -> None:
    path = tmp_path / "budget.sqlite"
    SqliteBudgetLedger(path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT)
    path.chmod(0o444)
    try:
        with pytest.raises(ContractError):
            SqliteBudgetLedger(
                path, max_budget=2, mechanism=MechanismKind.THRESHOLDOUT
            ).snapshot()
    finally:
        path.chmod(0o644)


def test_empty_vault_and_digest_length_mismatch(tmp_path: Path) -> None:
    from randi.adapters.holdout_vault import JsonlHoldoutVault

    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    vault = JsonlHoldoutVault(empty, tmp_path / "state.sqlite")
    with pytest.raises(ContractError, match="no cases"):
        vault.load_cases()
    filled = JsonlHoldoutVault(
        write_vault(tmp_path / "vault.jsonl", 1), tmp_path / "ok.sqlite"
    )
    case = filled.load_cases()[0]
    digest = filled.case_digest(case)
    assert not filled.verify_digest(case, digest[:-1])
