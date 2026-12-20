"""Isolated subprocess runner invariants (SEC-02, SEC-03)."""

from __future__ import annotations

import os
import stat
import sys
import time
import warnings
from pathlib import Path

import pytest
from tests.helpers import case_result
from tests.run_support import ENV_DUMP_SCRIPT, TIMEOUT_SCRIPT, write_script

from randi.adapters.env_scrub import looks_like_secret_name
from randi.adapters.sqlite_cache import SqliteCache
from randi.adapters.subprocess_runner import SubprocessAppRunner
from randi.domain.digests import sha256_json
from randi.domain.errors import ContractError
from randi.domain.infra import CACHE_SCHEMA_VERSION

IGNORE_STDIN_SCRIPT = """\
import time

time.sleep(30)
"""

GRANDCHILD_HOLDS_STDOUT_SCRIPT = """\
import json
import os
import sys
import time
from pathlib import Path

sys.stdout.write(json.dumps({"ok": True}))
sys.stdout.flush()
child = os.fork()
if child == 0:
    time.sleep(60)
    os._exit(0)
Path(__file__).with_name("grandchild.pid").write_text(str(child), encoding="utf-8")
os._exit(0)
"""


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


def test_non_finite_timeout_is_contract_error() -> None:
    with pytest.raises(ContractError, match="positive finite"):
        SubprocessAppRunner(timeout_seconds=float("nan"))
    with pytest.raises(ContractError, match="positive finite"):
        SubprocessAppRunner(timeout_seconds=float("inf"))
    with pytest.raises(ContractError, match="positive finite"):
        SubprocessAppRunner(timeout_seconds=0.0)


def test_large_stdin_timeout_does_not_hang(tmp_path: Path) -> None:
    script = write_script(tmp_path, "ignore_stdin.py", IGNORE_STDIN_SCRIPT)
    runner = SubprocessAppRunner(timeout_seconds=0.8, max_output_bytes=4096)
    payload = b"x" * (300 * 1024)
    started = time.perf_counter()
    outcome = runner.invoke([sys.executable, str(script)], payload)
    elapsed = time.perf_counter() - started
    assert outcome.timed_out is True
    assert elapsed < 5.0


def test_grandchild_holding_stdout_does_not_drop_output(tmp_path: Path) -> None:
    script = write_script(tmp_path, "hold_stdout.py", GRANDCHILD_HOLDS_STDOUT_SCRIPT)
    runner = SubprocessAppRunner(timeout_seconds=5, max_output_bytes=65536)
    started = time.perf_counter()
    outcome = runner.invoke([sys.executable, str(script)], b"")
    elapsed = time.perf_counter() - started
    assert elapsed < 5.0
    assert b'"ok": true' in outcome.stdout.lower() or b'"ok":true' in outcome.stdout
    pid_path = tmp_path / "grandchild.pid"
    assert pid_path.is_file()
    grandchild = int(pid_path.read_text(encoding="utf-8"))
    deadline = time.perf_counter() + 2.0
    alive = True
    while time.perf_counter() < deadline:
        try:
            os.kill(grandchild, 0)
        except OSError:
            alive = False
            break
        time.sleep(0.05)
    assert alive is False


def test_path_resolved_executable_digest_and_cache_miss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_a = tmp_path / "bin_a"
    bin_b = tmp_path / "bin_b"
    bin_a.mkdir()
    bin_b.mkdir()
    _write_tool(bin_a / "tool", "echo a\n")
    _write_tool(bin_b / "tool", "echo b\n")
    monkeypatch.delenv("PATH", raising=False)
    runner_a = SubprocessAppRunner(
        timeout_seconds=2, max_output_bytes=1024, extra_env={"PATH": str(bin_a)}
    )
    runner_b = SubprocessAppRunner(
        timeout_seconds=2, max_output_bytes=1024, extra_env={"PATH": str(bin_b)}
    )
    argv = ["tool"]
    digest_a = runner_a.runner_digest(argv)
    digest_b = runner_b.runner_digest(argv)
    assert digest_a != digest_b
    cache = SqliteCache(tmp_path / "cache.sqlite")
    row = case_result()
    case_digest = sha256_json("path-tool-case")
    scorer_digest = sha256_json("path-tool-scorer")
    cache.put(
        case_digest=case_digest,
        runner_digest=digest_a,
        scorer_digest=scorer_digest,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
        result=row,
    )
    assert (
        cache.get(
            case_digest=case_digest,
            runner_digest=digest_a,
            scorer_digest=scorer_digest,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is not None
    )
    assert (
        cache.get(
            case_digest=case_digest,
            runner_digest=digest_b,
            scorer_digest=scorer_digest,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is None
    )


def test_inherited_allowlist_env_changes_digest_and_cache_miss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANG", "C")
    runner_c = SubprocessAppRunner(timeout_seconds=2, max_output_bytes=1024)
    digest_c = runner_c.runner_digest([sys.executable])
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    runner_en = SubprocessAppRunner(timeout_seconds=2, max_output_bytes=1024)
    digest_en = runner_en.runner_digest([sys.executable])
    assert digest_c != digest_en
    cache = SqliteCache(tmp_path / "cache.sqlite")
    row = case_result()
    case_digest = sha256_json("lang-case")
    scorer_digest = sha256_json("lang-scorer")
    cache.put(
        case_digest=case_digest,
        runner_digest=digest_c,
        scorer_digest=scorer_digest,
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
        result=row,
    )
    assert (
        cache.get(
            case_digest=case_digest,
            runner_digest=digest_en,
            scorer_digest=scorer_digest,
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        is None
    )


def test_invoke_closes_stdio_without_resource_warnings(tmp_path: Path) -> None:
    script = write_script(tmp_path, "ok.py", "import sys; sys.stdout.write('ok')\n")
    runner = SubprocessAppRunner(timeout_seconds=2, max_output_bytes=4096)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        outcome = runner.invoke([sys.executable, str(script)], b"")
    assert outcome.returncode == 0
    leaked = [
        str(item.message)
        for item in caught
        if issubclass(item.category, ResourceWarning)
        and "unclosed file" in str(item.message)
    ]
    assert leaked == []


def _write_tool(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
