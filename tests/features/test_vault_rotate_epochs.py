"""pytest-bdd steps for vault rotate and epochs."""

from __future__ import annotations

import stat
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.run_support import HOLDOUT_PHRASE, write_vault

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.vault_epochs import VaultDirectory
from randi.cli import main
from randi.domain.errors import ContractError
from randi.domain.models import VaultEpochRecord

scenarios("vault_rotate_epochs.feature")


def _as_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AssertionError(f"expected int, got {value!r}")
    return value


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


@dataclass
class World:
    tmp: Path
    vault_dir: Path
    first: Path | None = None
    second: Path | None = None
    stdout: str = ""
    stderr: str = ""
    code: int = 0
    previous_epoch: int = 0
    previous_key: str = ""
    mtimes: dict[str, tuple[int, int, int]] = field(
        default_factory=dict[str, tuple[int, int, int]]
    )
    cases_before: bytes = b""


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path, vault_dir=tmp_path / "vault")


@given("a vault directory with an installed holdout epoch")
def installed_epoch(world: World) -> None:
    world.first = write_vault(world.tmp / "h1.jsonl", 2)
    code = main(
        [
            "vault",
            "rotate",
            "--vault",
            str(world.vault_dir),
            "--new-holdout",
            str(world.first),
        ]
    )
    assert code == 0
    listed = VaultDirectory(world.vault_dir).list_epochs()
    world.previous_epoch = _as_int(listed[0]["epoch_id"])
    world.previous_key = str(listed[0]["hmac_key_id"])


@given("the active epoch has consumed one query")
def consume_one(world: World) -> None:
    store = VaultDirectory(world.vault_dir)
    JsonlHoldoutVault(store.cases_path, store.query_state_path).consume_query()
    assert store.query_vault().query_count() == 1


@given("a vault directory with two disjoint holdout epochs")
def two_epochs(world: World) -> None:
    world.first = write_vault(world.tmp / "h1.jsonl", 2)
    world.second = write_vault(world.tmp / "h2.jsonl", 2, phrase="SECOND_NOTE")
    assert (
        main(
            [
                "vault",
                "rotate",
                "--vault",
                str(world.vault_dir),
                "--new-holdout",
                str(world.first),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "vault",
                "rotate",
                "--vault",
                str(world.vault_dir),
                "--new-holdout",
                str(world.second),
            ]
        )
        == 0
    )


@when("the operator rotates to a disjoint holdout")
def rotate_disjoint(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.second = write_vault(world.tmp / "h2.jsonl", 2, phrase="SECOND_NOTE")
    world.code = main(
        [
            "vault",
            "rotate",
            "--vault",
            str(world.vault_dir),
            "--new-holdout",
            str(world.second),
        ]
    )
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err


@when("the operator rotates using the same holdout")
def rotate_same(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.first is not None
    world.code = main(
        [
            "vault",
            "rotate",
            "--vault",
            str(world.vault_dir),
            "--new-holdout",
            str(world.first),
        ]
    )
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err


@when("the operator rotates with allow-overlap and reason calendar-refresh")
def rotate_override(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.first is not None
    world.code = main(
        [
            "vault",
            "rotate",
            "--vault",
            str(world.vault_dir),
            "--new-holdout",
            str(world.first),
            "--allow-overlap",
            "--reason",
            "calendar-refresh",
        ]
    )
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err


@given("a legacy vault directory with cases.jsonl and no epoch ledger")
def legacy_vault(world: World) -> None:
    world.vault_dir.mkdir()
    world.first = write_vault(world.vault_dir / "cases.jsonl", 2)
    world.mtimes = _tree_mtimes(world.vault_dir)


@when("the operator lists vault epochs as json")
def list_json(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.code = main(
        ["vault", "epochs", "--vault", str(world.vault_dir), "--format", "json"]
    )
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err


@then("the new epoch_id is previous plus one")
def epoch_incremented(world: World) -> None:
    listed = VaultDirectory(world.vault_dir).list_epochs()
    assert world.code == 0
    assert _as_int(listed[-1]["epoch_id"]) == world.previous_epoch + 1


@then("the new hmac_key_id differs from the previous epoch")
def new_key(world: World) -> None:
    listed = VaultDirectory(world.vault_dir).list_epochs()
    assert str(listed[-1]["hmac_key_id"]) != world.previous_key


@then("the new epoch query count is 0")
def fresh_budget(world: World) -> None:
    store = VaultDirectory(world.vault_dir)
    assert store.query_vault().query_count() == 0
    assert store.query_vault().query_counts_by_epoch()[2] == 0


@then("the previous epoch query count remains 1")
def previous_budget(world: World) -> None:
    counts = VaultDirectory(world.vault_dir).query_vault().query_counts_by_epoch()
    assert counts[1] == 1


@then("the previous epoch cases are retained read-only")
def retired_readonly(world: World) -> None:
    retired = world.vault_dir / "retired" / "1" / "cases.jsonl"
    assert retired.is_file()
    with pytest.raises(ContractError, match="read-only"):
        JsonlHoldoutVault(
            retired, world.tmp / "ro.sqlite", read_only=True
        ).consume_query()


@then("rotation output contains no holdout plaintext")
def zero_leak(world: World) -> None:
    blob = world.stdout + world.stderr
    assert HOLDOUT_PHRASE not in blob
    ledger = world.vault_dir / "epochs.jsonl"
    if ledger.is_file():
        assert HOLDOUT_PHRASE not in ledger.read_text(encoding="utf-8")


@then("rotation fails with overlap_count in the error")
def overlap_error(world: World) -> None:
    assert world.code == 2
    assert "overlap_count" in world.stderr


@then("the epoch ledger still has one epoch")
def still_one(world: World) -> None:
    assert len(VaultDirectory(world.vault_dir).list_epochs()) == 1


@then("rotation succeeds with a recorded override reason")
def override_ok(world: World) -> None:
    assert world.code == 0
    listed = VaultDirectory(world.vault_dir).list_epochs()
    assert listed[-1]["override_reason"] == "calendar-refresh"


@then("vault epochs listing includes the override reason")
def listing_reason(world: World) -> None:
    md = VaultDirectory(world.vault_dir).render_markdown()
    assert "calendar-refresh" in md


@then("the listing includes epoch 1 and epoch 2")
def both_epochs(world: World) -> None:
    assert world.code == 0
    assert '"epoch_id": 1' in world.stdout
    assert '"epoch_id": 2' in world.stdout


@then("the listing contains no holdout plaintext")
def listing_zero_leak(world: World) -> None:
    assert HOLDOUT_PHRASE not in world.stdout + world.stderr
    assert "SECOND_NOTE" not in world.stdout + world.stderr


@then("the listing includes synthesized epoch 1")
def synthesized_epoch(world: World) -> None:
    assert world.code == 0
    assert '"epoch_id": 1' in world.stdout
    assert not (world.vault_dir / "epochs.jsonl").exists()


@then("the vault directory files and mtimes are unchanged")
def mtimes_unchanged(world: World) -> None:
    assert _tree_mtimes(world.vault_dir) == world.mtimes


@when("rotation fails after writing the new holdout")
def rotate_partial_failure(
    world: World,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world.second = write_vault(world.tmp / "h2.jsonl", 2, phrase="SECOND_NOTE")
    world.cases_before = (world.vault_dir / "cases.jsonl").read_bytes()

    def boom(_self: VaultDirectory, _record: VaultEpochRecord) -> None:
        raise OSError("injected write failure")

    monkeypatch.setattr(VaultDirectory, "_append_ledger", boom)
    world.code = main(
        [
            "vault",
            "rotate",
            "--vault",
            str(world.vault_dir),
            "--new-holdout",
            str(world.second),
        ]
    )
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err


@then("the vault remains on the previous epoch")
def remains_previous(world: World) -> None:
    listed = VaultDirectory(world.vault_dir).list_epochs()
    assert world.code == 2
    assert len(listed) == 1
    assert _as_int(listed[0]["epoch_id"]) == 1
    assert (world.vault_dir / "cases.jsonl").read_bytes() == world.cases_before
    assert not (world.vault_dir / "retired").exists()
