"""Smoke tests for the Randi CLI."""

from __future__ import annotations

import subprocess
import sys

import pytest

import randi
from randi.cli import main


def test_cli_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "usage:" in captured.out.lower()
    assert "randi" in captured.out.lower()


def test_cli_version_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert randi.__version__ in captured.out
    assert "0.4.0" in captured.out


def test_module_entrypoint_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "randi", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout.lower()


def test_module_entrypoint_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "randi", "--version"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert randi.__version__ in result.stdout
    assert "0.4.0" in result.stdout


def test_console_script_help() -> None:
    result = subprocess.run(
        ["randi", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout.lower()


def test_console_script_version() -> None:
    result = subprocess.run(
        ["randi", "--version"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert randi.__version__ in result.stdout
    assert "0.4.0" in result.stdout
