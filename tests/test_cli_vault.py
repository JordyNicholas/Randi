"""CLI tests for `randi vault rotate` and `randi vault epochs`."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.run_support import HOLDOUT_PHRASE, write_vault

from randi.cli import main


def test_vault_rotate_and_epochs_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vault_dir = tmp_path / "vault"
    first = write_vault(tmp_path / "h1.jsonl", 2)
    second = write_vault(tmp_path / "h2.jsonl", 2, phrase="ROTATED_NOTE")
    code = main(
        ["vault", "rotate", "--vault", str(vault_dir), "--new-holdout", str(first)]
    )
    out = capsys.readouterr()
    assert code == 0
    assert "epoch_id=1" in out.out
    assert HOLDOUT_PHRASE not in out.out + out.err
    code = main(
        ["vault", "rotate", "--vault", str(vault_dir), "--new-holdout", str(first)]
    )
    out = capsys.readouterr()
    assert code == 2
    assert "overlap_count=2" in out.err
    assert HOLDOUT_PHRASE not in out.out + out.err
    code = main(
        [
            "vault",
            "rotate",
            "--vault",
            str(vault_dir),
            "--new-holdout",
            str(second),
        ]
    )
    out = capsys.readouterr()
    assert code == 0
    assert "epoch_id=2" in out.out
    code = main(["vault", "epochs", "--vault", str(vault_dir), "--format", "json"])
    out = capsys.readouterr()
    assert code == 0
    assert '"epoch_id": 1' in out.out
    assert '"epoch_id": 2' in out.out
    assert HOLDOUT_PHRASE not in out.out
    assert "ROTATED_NOTE" not in out.out


def test_vault_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["vault", "--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "rotate" in captured.out
    assert "epochs" in captured.out
