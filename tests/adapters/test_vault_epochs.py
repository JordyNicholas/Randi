"""Holdout vault rotation and epoch listing (ADR 0013). Zero-leak."""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path

import pytest
from tests.run_support import HOLDOUT_PHRASE, write_vault

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.adapters.vault_epochs import VaultDirectory
from randi.application.adaptive_query import submit_adaptive_query
from randi.cli import main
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


def _tree_mtimes(root: Path) -> dict[str, tuple[int, int, int]]:
    snapshot: dict[str, tuple[int, int, int]] = {}
    for path in sorted(root.rglob("*")):
        info = path.stat()
        size = info.st_size if path.is_file() else -1
        snapshot[str(path.relative_to(root))] = (
            stat.S_IMODE(info.st_mode),
            info.st_mtime_ns,
            size,
        )
    return snapshot


def _tree_bytes(root: Path) -> dict[str, bytes]:
    snapshot: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snapshot[str(path.relative_to(root))] = path.read_bytes()
    return snapshot


def _write_legacy_query_state(path: Path, *, query_count: int) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE query_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                query_count INTEGER NOT NULL CHECK (query_count >= 0)
            )
            """
        )
        conn.execute(
            "INSERT INTO query_state (id, query_count) VALUES (1, ?)",
            (query_count,),
        )
        conn.commit()
    finally:
        conn.close()


def _write_v2_budget(path: Path, *, max_budget: int, consumed: int) -> None:
    remaining = max_budget - consumed
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE budget_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                remaining INTEGER NOT NULL,
                consumed INTEGER NOT NULL,
                max_budget INTEGER NOT NULL,
                r_best REAL,
                mechanism TEXT NOT NULL,
                last_kind TEXT,
                last_released_score REAL,
                last_improved INTEGER,
                threshold_gamma REAL,
                schema_version INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO budget_state (
                id, remaining, consumed, max_budget, r_best, mechanism,
                last_kind, last_released_score, last_improved, threshold_gamma,
                schema_version
            ) VALUES (1, ?, ?, ?, NULL, 'thresholdout', NULL, NULL, NULL, NULL, 2)
            """,
            (remaining, consumed, max_budget),
        )
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
    finally:
        conn.close()


def test_unepoch_cases_jsonl_lists_as_epoch_one_without_writing(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    write_vault(vault_dir / "cases.jsonl", 2)
    before = _tree_mtimes(vault_dir)
    listed = VaultDirectory(vault_dir).list_epochs()
    assert len(listed) == 1
    assert listed[0]["epoch_id"] == 1
    assert listed[0]["n_cases"] == 2
    assert listed[0]["active"] is True
    assert not (vault_dir / "epochs.jsonl").exists()
    assert not (vault_dir / "keys").exists()
    assert not (vault_dir / "query.sqlite").exists()
    assert _tree_mtimes(vault_dir) == before


def test_cli_vault_epochs_is_read_only_on_legacy_vault(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    write_vault(vault_dir / "cases.jsonl", 2)
    before = _tree_mtimes(vault_dir)
    code = main(["vault", "epochs", "--vault", str(vault_dir), "--format", "json"])
    captured = capsys.readouterr()
    assert code == 0
    assert '"epoch_id": 1' in captured.out
    assert HOLDOUT_PHRASE not in captured.out + captured.err
    assert _tree_mtimes(vault_dir) == before
    assert list(vault_dir.iterdir()) == [vault_dir / "cases.jsonl"]


def test_rotate_migrates_legacy_vault_then_installs_epoch_two(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    write_vault(vault_dir / "cases.jsonl", 2, phrase="OLD_NOTE")
    incoming = write_vault(tmp_path / "h2.jsonl", 2, phrase="NEW_NOTE")
    record = VaultDirectory(vault_dir).rotate(incoming)
    assert record.epoch_id == 2
    listed = VaultDirectory(vault_dir).list_epochs()
    assert [row["epoch_id"] for row in listed] == [1, 2]
    assert (vault_dir / "epochs.jsonl").is_file()
    assert (vault_dir / "retired" / "1" / "cases.jsonl").is_file()


def test_mint_hmac_key_creates_0600_exclusively(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_hex = "aa" * 8

    def fixed_hex(_n: int) -> str:
        return key_hex

    def fixed_bytes(n: int) -> bytes:
        return b"\x01" * n

    monkeypatch.setattr("randi.adapters.vault_epochs.secrets.token_hex", fixed_hex)
    monkeypatch.setattr("randi.adapters.vault_epochs.secrets.token_bytes", fixed_bytes)
    vault_dir = tmp_path / "vault"
    first = write_vault(tmp_path / "h1.jsonl", 2, phrase="ONE")
    second = write_vault(tmp_path / "h2.jsonl", 2, phrase="TWO")
    store = VaultDirectory(vault_dir)
    previous = os.umask(0)
    try:
        record = store.rotate(first)
    finally:
        os.umask(previous)
    key_id = record.hmac_key_id
    assert key_id == f"k-{key_hex}"
    path = vault_dir / "keys" / key_id
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_bytes() == b"\x01" * 32
    with pytest.raises(FileExistsError):
        store.rotate(second)
    assert path.read_bytes() == b"\x01" * 32
    assert len(VaultDirectory(vault_dir).list_epochs()) == 1


def test_mint_hmac_key_cleans_up_on_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_dir = tmp_path / "vault"
    holdout = write_vault(tmp_path / "h1.jsonl", 1)
    store = VaultDirectory(vault_dir)

    def boom(_fd: int, _data: bytes) -> int:
        raise OSError("injected write failure")

    monkeypatch.setattr("randi.adapters.vault_epochs.os.write", boom)
    with pytest.raises(OSError, match="injected write failure"):
        store.rotate(holdout)
    keys = vault_dir / "keys"
    leftover = list(keys.iterdir()) if keys.is_dir() else []
    assert leftover == []


def test_corrupted_epochs_ledger_fails_closed(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    first = write_vault(tmp_path / "h1.jsonl", 2)
    store = VaultDirectory(vault_dir)
    store.rotate(first)
    ledger = vault_dir / "epochs.jsonl"
    ledger.write_text("{not-json\n", encoding="utf-8")
    with pytest.raises(ContractError, match="epoch ledger") as listed:
        store.list_epochs()
    assert HOLDOUT_PHRASE not in str(listed.value)
    incoming = write_vault(tmp_path / "h2.jsonl", 2, phrase="OTHER")
    with pytest.raises(ContractError, match="epoch ledger") as rotated:
        store.rotate(incoming)
    assert HOLDOUT_PHRASE not in str(rotated.value)
    assert "OTHER" not in str(rotated.value)


def test_rotate_migrates_legacy_query_and_v2_budget(tmp_path: Path) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    write_vault(vault_dir / "cases.jsonl", 2, phrase="LEGACY")
    _write_legacy_query_state(vault_dir / "query.sqlite", query_count=3)
    _write_v2_budget(vault_dir / "budget.sqlite", max_budget=4, consumed=1)
    incoming = write_vault(tmp_path / "h2.jsonl", 2, phrase="NEXT")
    record = VaultDirectory(vault_dir).rotate(incoming)
    assert record.epoch_id == 2
    store = VaultDirectory(vault_dir)
    counts = store.query_vault().query_counts_by_epoch()
    assert counts[1] == 3
    assert counts[2] == 0
    budget = SqliteBudgetLedger(
        vault_dir / "budget.sqlite",
        max_budget=4,
        mechanism=MechanismKind.THRESHOLDOUT,
    )
    assert budget.snapshot().epoch_id == 2
    assert budget.snapshot().consumed == 0
    assert budget.consumption_by_epoch()[1] == 1
    assert budget.consumption_by_epoch()[2] == 0


def test_rotate_rolls_back_when_later_step_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_dir = tmp_path / "vault"
    first = write_vault(tmp_path / "h1.jsonl", 2, phrase="KEEP_ME")
    second = write_vault(tmp_path / "h2.jsonl", 2, phrase="NEW_HOLD")
    store = VaultDirectory(vault_dir)
    store.rotate(first)
    _consume_budget(vault_dir / "budget.sqlite")
    before_epochs = store.list_epochs()
    before_files = _tree_bytes(vault_dir)

    def boom(_self: SqliteBudgetLedger) -> int:
        raise OSError("injected archive failure")

    monkeypatch.setattr(SqliteBudgetLedger, "archive_and_reset", boom)
    with pytest.raises(OSError, match="injected archive failure"):
        store.rotate(second)
    assert _tree_bytes(vault_dir) == before_files
    after = VaultDirectory(vault_dir).list_epochs()
    assert [row["epoch_id"] for row in after] == [
        row["epoch_id"] for row in before_epochs
    ]
    assert (vault_dir / "cases.jsonl").read_bytes() == before_files["cases.jsonl"]
    blob = VaultDirectory(vault_dir).render_json()
    assert "NEW_HOLD" not in blob
    assert "KEEP_ME" not in blob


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
