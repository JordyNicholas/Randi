"""Holdout vault rotation and epoch listing (ADR 0013). Zero-leak."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.run_support import HOLDOUT_PHRASE, write_vault

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.adapters.vault_epochs import VaultDirectory
from randi.application.adaptive_query import submit_adaptive_query
from randi.domain.adaptive import MechanismKind, ThresholdoutParams
from randi.domain.errors import ContractError
from randi.domain.noise import SeededNoise


def _consume_budget(path: Path) -> None:
    ledger = SqliteBudgetLedger(
        path, max_budget=4, mechanism=MechanismKind.THRESHOLDOUT
    )
    submit_adaptive_query(
        ledger=ledger,
        visible_score=0.9,
        holdout_score=0.1,
        thresholdout=ThresholdoutParams(threshold=0.0, sigma=0.0),
        ladder=None,
        noise=SeededNoise(seed=1),
    )


def test_rotate_empty_dir_installs_epoch_one(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    holdout = write_vault(tmp_path / "h1.jsonl", 3)
    record = VaultDirectory(vault_dir).rotate(holdout)
    assert record.epoch_id == 1
    assert record.overlap_count == 0
    assert record.n_cases == 3
    assert record.hmac_key_id.startswith("k-")
    assert HOLDOUT_PHRASE not in record.holdout_digest
    listed = VaultDirectory(vault_dir).list_epochs()
    assert listed[0]["active"] is True
    assert listed[0]["query_count"] == 0


def test_rotate_mints_new_key_and_fresh_query_budget(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    first = write_vault(tmp_path / "h1.jsonl", 2, phrase="FIRST_NOTE")
    second = write_vault(tmp_path / "h2.jsonl", 2, phrase="SECOND_NOTE")
    store = VaultDirectory(vault_dir)
    epoch1 = store.rotate(first)
    JsonlHoldoutVault(store.cases_path, store.query_state_path).consume_query()
    assert store.query_vault().query_count() == 1
    epoch2 = store.rotate(second)
    assert epoch2.epoch_id == epoch1.epoch_id + 1
    assert epoch2.hmac_key_id != epoch1.hmac_key_id
    assert store.query_vault().query_count() == 0
    counts = store.query_vault().query_counts_by_epoch()
    assert counts[1] == 1
    assert counts[2] == 0
    retired = vault_dir / "retired" / "1" / "cases.jsonl"
    assert retired.is_file()
    with pytest.raises(ContractError, match="read-only"):
        JsonlHoldoutVault(
            retired, tmp_path / "other.sqlite", read_only=True
        ).consume_query()


def test_default_overlap_aborts_without_mutation(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    holdout = write_vault(tmp_path / "h1.jsonl", 2)
    store = VaultDirectory(vault_dir)
    store.rotate(holdout)
    before = (vault_dir / "epochs.jsonl").read_text(encoding="utf-8")
    with pytest.raises(ContractError, match="overlap_count=2") as exc_info:
        store.rotate(holdout)
    message = str(exc_info.value)
    assert HOLDOUT_PHRASE not in message
    assert "h-0" not in message
    after = (vault_dir / "epochs.jsonl").read_text(encoding="utf-8")
    assert after == before
    listed = store.list_epochs()
    assert len(listed) == 1
    assert listed[0]["epoch_id"] == 1


def test_allow_overlap_requires_non_empty_reason(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    holdout = write_vault(tmp_path / "h1.jsonl", 1)
    store = VaultDirectory(vault_dir)
    store.rotate(holdout)
    with pytest.raises(ContractError, match="non-empty reason"):
        store.rotate(holdout, allow_overlap=True, reason="   ")
    with pytest.raises(ContractError, match="non-empty reason"):
        store.rotate(holdout, allow_overlap=True, reason=None)
    record = store.rotate(holdout, allow_overlap=True, reason="calendar-refresh")
    assert record.epoch_id == 2
    assert record.overlap_count == 1
    assert record.override_reason == "calendar-refresh"
    listed = store.list_epochs()
    assert listed[1]["override_reason"] == "calendar-refresh"
    blob = store.render_json() + store.render_markdown()
    assert HOLDOUT_PHRASE not in blob
    assert "calendar-refresh" in blob


def test_budget_sqlite_resets_on_rotate(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    first = write_vault(tmp_path / "h1.jsonl", 1, phrase="ONE")
    second = write_vault(tmp_path / "h2.jsonl", 1, phrase="TWO")
    store = VaultDirectory(vault_dir)
    store.rotate(first)
    budget = vault_dir / "budget.sqlite"
    _consume_budget(budget)
    assert (
        SqliteBudgetLedger(budget, max_budget=4, mechanism=MechanismKind.THRESHOLDOUT)
        .snapshot()
        .consumed
        == 1
    )
    store.rotate(second)
    ledger = SqliteBudgetLedger(
        budget, max_budget=4, mechanism=MechanismKind.THRESHOLDOUT
    )
    assert ledger.snapshot().epoch_id == 2
    assert ledger.snapshot().consumed == 0
    assert ledger.consumption_by_epoch()[1] == 1
    assert ledger.consumption_by_epoch()[2] == 0


def test_unepoch_cases_jsonl_migrates_as_epoch_one(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    write_vault(vault_dir / "cases.jsonl", 2)
    listed = VaultDirectory(vault_dir).list_epochs()
    assert len(listed) == 1
    assert listed[0]["epoch_id"] == 1
    assert listed[0]["n_cases"] == 2


def test_epochs_listing_and_errors_are_zero_leak(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    first = write_vault(tmp_path / "h1.jsonl", 2)
    second = write_vault(tmp_path / "h2.jsonl", 2, phrase="OTHER_PHRASE")
    store = VaultDirectory(vault_dir)
    store.rotate(first)
    store.rotate(second)
    rendered = store.render_json() + store.render_markdown()
    assert HOLDOUT_PHRASE not in rendered
    assert "OTHER_PHRASE" not in rendered
    assert "input" not in rendered
    ledger = (vault_dir / "epochs.jsonl").read_text(encoding="utf-8")
    assert HOLDOUT_PHRASE not in ledger
    assert "OTHER_PHRASE" not in ledger
    key_files = list((vault_dir / "keys").iterdir())
    assert len(key_files) == 2
    for key_path in key_files:
        assert key_path.name not in ledger or key_path.name.startswith("k-")
        assert key_path.read_bytes() not in rendered.encode()
