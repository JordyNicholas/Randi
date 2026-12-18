"""Holdout vault query budget and digest tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.run_support import HOLDOUT_PHRASE, write_vault

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.domain.errors import ContractError, QueryBudgetExceeded


def test_load_cases_and_stable_digest(tmp_path: Path) -> None:
    vault_path = write_vault(tmp_path / "vault.jsonl", 3)
    vault = JsonlHoldoutVault(vault_path, tmp_path / "state.sqlite")
    cases = vault.load_cases()
    assert len(cases) == 3
    digest = vault.case_digest(cases[0])
    assert vault.verify_digest(cases[0], digest)
    assert not vault.verify_digest(cases[0], "0" * 64)
    again = JsonlHoldoutVault(vault_path, tmp_path / "state2.sqlite")
    assert again.case_digest(again.load_cases()[0]) == digest


def test_digest_changes_when_input_changes(tmp_path: Path) -> None:
    path = tmp_path / "vault.jsonl"
    write_vault(path, 1)
    vault = JsonlHoldoutVault(path, tmp_path / "state.sqlite")
    original = vault.case_digest(vault.load_cases()[0])
    write_vault(path, 1, phrase="DIFFERENT_NOTE")
    changed = vault.case_digest(vault.load_cases()[0])
    assert original != changed


def test_query_counter_is_monotonic(tmp_path: Path) -> None:
    vault = JsonlHoldoutVault(
        write_vault(tmp_path / "vault.jsonl", 1),
        tmp_path / "state.sqlite",
    )
    assert vault.query_count() == 0
    assert vault.consume_query() == 1
    assert vault.consume_query() == 2
    other = JsonlHoldoutVault(
        tmp_path / "vault.jsonl",
        tmp_path / "state.sqlite",
    )
    assert other.query_count() == 2


def test_query_budget_fails_closed_without_case_ids(tmp_path: Path) -> None:
    vault = JsonlHoldoutVault(
        write_vault(tmp_path / "vault.jsonl", 2),
        tmp_path / "state.sqlite",
        max_queries=1,
    )
    vault.consume_query()
    with pytest.raises(QueryBudgetExceeded, match="query budget exceeded") as exc_info:
        vault.consume_query()
    message = str(exc_info.value)
    assert HOLDOUT_PHRASE not in message
    assert "h-0" not in message
    assert vault.query_count() == 1


def test_invalid_row_error_omits_raw_line(tmp_path: Path) -> None:
    path = tmp_path / "vault.jsonl"
    path.write_text(f'{{"note": "{HOLDOUT_PHRASE}"}}\n', encoding="utf-8")
    vault = JsonlHoldoutVault(path, tmp_path / "state.sqlite")
    with pytest.raises(ContractError, match="vault row 1 is invalid") as exc_info:
        vault.load_cases()
    assert HOLDOUT_PHRASE not in str(exc_info.value)


def test_corrupt_query_state_is_contract_error(tmp_path: Path) -> None:
    state = tmp_path / "state.sqlite"
    state.write_bytes(b"this is not a sqlite database")
    with pytest.raises(ContractError):
        JsonlHoldoutVault(write_vault(tmp_path / "vault.jsonl", 1), state)


def test_duplicate_case_id_is_contract_error(tmp_path: Path) -> None:
    path = tmp_path / "vault.jsonl"
    line = (
        '{"case_id":"h-0","split":"holdout","is_protected":false,'
        '"input":{"n":1},"expected":{"value":1}}\n'
    )
    path.write_text(line + line, encoding="utf-8")
    vault = JsonlHoldoutVault(path, tmp_path / "state.sqlite")
    with pytest.raises(ContractError, match="duplicate"):
        vault.load_cases()
