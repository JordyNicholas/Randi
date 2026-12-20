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


def test_malformed_json_row_is_invalid_without_payload(tmp_path: Path) -> None:
    path = tmp_path / "vault.jsonl"
    path.write_text("{not-json\n", encoding="utf-8")
    vault = JsonlHoldoutVault(path, tmp_path / "state.sqlite")
    with pytest.raises(ContractError, match="vault row 1 is invalid") as exc_info:
        vault.load_cases()
    assert "not-json" not in str(exc_info.value)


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


def test_deeply_nested_vault_row_is_invalid_without_payload(tmp_path: Path) -> None:
    path = tmp_path / "vault.jsonl"
    path.write_text("[" * 2000 + "0" + "]" * 2000 + "\n", encoding="utf-8")
    vault = JsonlHoldoutVault(path, tmp_path / "state.sqlite")
    with pytest.raises(ContractError, match="invalid") as exc_info:
        vault.load_cases()
    assert "[" * 20 not in str(exc_info.value)


def test_max_queries_must_be_at_least_one(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="max_queries"):
        JsonlHoldoutVault(
            write_vault(tmp_path / "vault.jsonl", 1),
            tmp_path / "state.sqlite",
            max_queries=0,
        )


def test_json_loads_recursion_error_is_content_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_text: object) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("randi.adapters.holdout_vault.json.loads", boom)
    vault = JsonlHoldoutVault(
        write_vault(tmp_path / "vault.jsonl", 1), tmp_path / "state.sqlite"
    )
    with pytest.raises(ContractError, match="invalid") as exc_info:
        vault.load_cases()
    assert "RecursionError" not in str(exc_info.value)
    assert "too deep" not in str(exc_info.value)


def test_missing_query_state_row_fails_closed(tmp_path: Path) -> None:
    import sqlite3

    vault_path = write_vault(tmp_path / "vault.jsonl", 1)
    state = tmp_path / "state.sqlite"
    vault = JsonlHoldoutVault(vault_path, state)
    conn = sqlite3.connect(state)
    try:
        conn.execute("DELETE FROM query_state")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ContractError, match="missing"):
        vault.query_count()
    with pytest.raises(ContractError, match="missing"):
        vault.consume_query()


def test_dropped_query_state_table_maps_to_contract_error(tmp_path: Path) -> None:
    import sqlite3

    vault_path = write_vault(tmp_path / "vault.jsonl", 1)
    state = tmp_path / "state.sqlite"
    vault = JsonlHoldoutVault(vault_path, state)
    conn = sqlite3.connect(state)
    try:
        conn.execute("DROP TABLE query_state")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ContractError, match="cannot read"):
        vault.query_count()
    with pytest.raises(ContractError, match="cannot update"):
        vault.consume_query()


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
