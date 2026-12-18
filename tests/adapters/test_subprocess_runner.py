"""Isolated subprocess runner invariants (SEC-02, SEC-03)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from tests.run_support import ENV_DUMP_SCRIPT, TIMEOUT_SCRIPT, write_script

from randi.adapters.env_scrub import looks_like_secret_name
from randi.adapters.subprocess_runner import SubprocessAppRunner
from randi.domain.errors import ContractError


def test_string_argv_is_rejected_not_shelled(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    runner = SubprocessAppRunner(timeout_seconds=2, max_output_bytes=4096)
    with pytest.raises(ContractError, match="argv list"):
        runner.invoke(f"touch {marker}", b"")  # type: ignore[arg-type]
    assert not marker.exists()


def test_shell_metacharacters_are_literal_argv(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    runner = SubprocessAppRunner(timeout_seconds=2, max_output_bytes=4096)
    outcome = runner.invoke([f"; touch {marker}"], b"")
    assert not marker.exists()
    assert outcome.returncode != 0
    assert marker.name.encode() not in outcome.stdout
    assert marker.name.encode() not in outcome.stderr


def test_parent_secrets_are_not_in_child_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RANDI_HMAC_KEY", "super-secret-hmac")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GATE_HOLDOUT_PATH", str(tmp_path / "vault.jsonl"))
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
    script = write_script(tmp_path, "dump_env.py", ENV_DUMP_SCRIPT)
    runner = SubprocessAppRunner(timeout_seconds=5, max_output_bytes=65536)
    outcome = runner.invoke([sys.executable, str(script)], b'{"n":1}')
    assert outcome.returncode == 0
    dumped = (tmp_path / "env.json").read_text(encoding="utf-8")
    assert "super-secret-hmac" not in dumped
    assert "sk-test" not in dumped
    assert "aws-secret" not in dumped
    assert "GATE_HOLDOUT_PATH" not in dumped
    assert "RANDI_HMAC_KEY" not in dumped
    assert "OPENAI_API_KEY" not in dumped


def test_secret_allowlist_is_rejected() -> None:
    with pytest.raises(ContractError, match="secret"):
        SubprocessAppRunner(extra_allowlist=("RANDI_HMAC_KEY",))
    with pytest.raises(ContractError, match="secret"):
        SubprocessAppRunner(extra_env={"OPENAI_API_KEY": "nope"})


def test_timeout_sets_timed_out(tmp_path: Path) -> None:
    script = write_script(tmp_path, "sleep.py", TIMEOUT_SCRIPT)
    runner = SubprocessAppRunner(timeout_seconds=0.2, max_output_bytes=4096)
    outcome = runner.invoke([sys.executable, str(script)], b"")
    assert outcome.timed_out is True


def test_output_is_truncated(tmp_path: Path) -> None:
    script = write_script(
        tmp_path,
        "flood.py",
        "import sys\nsys.stdout.write('x' * 10000)\n",
    )
    runner = SubprocessAppRunner(timeout_seconds=5, max_output_bytes=64)
    outcome = runner.invoke([sys.executable, str(script)], b"")
    assert outcome.truncated is True
    assert len(outcome.stdout) <= 64


def test_looks_like_secret_name() -> None:
    assert looks_like_secret_name("RANDI_HMAC_KEY")
    assert looks_like_secret_name("OPENAI_API_KEY")
    assert looks_like_secret_name("GATE_HOLDOUT_PATH")
    assert not looks_like_secret_name("PATH")
    assert not looks_like_secret_name("LANG")


def test_runner_digest_changes_when_script_changes(tmp_path: Path) -> None:
    script = write_script(tmp_path, "app.py", "print(1)\n")
    runner = SubprocessAppRunner(timeout_seconds=2, max_output_bytes=1024)
    argv = [sys.executable, str(script)]
    first = runner.runner_digest(argv)
    script.write_text("print(2)\n", encoding="utf-8")
    runner2 = SubprocessAppRunner(timeout_seconds=2, max_output_bytes=1024)
    second = runner2.runner_digest(argv)
    assert first != second
