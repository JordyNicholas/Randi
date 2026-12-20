"""pytest-bdd steps for trusted execution scenarios."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from tests.run_support import (
    BASELINE_SCRIPT,
    CANDIDATE_SCRIPT,
    CANDIDATE_STDERR,
    CRASH_SCRIPT,
    ENV_DUMP_SCRIPT,
    HOLDOUT_PHRASE,
    TIMEOUT_SCRIPT,
    python_command,
    write_policy,
    write_script,
    write_vault,
)

from randi.cli import main

scenarios("trusted_execution.feature")


@dataclass
class World:
    tmp: Path
    vault: Path | None = None
    baseline: str = ""
    candidate: str = ""
    config: Path | None = None
    cache: Path | None = None
    state: Path | None = None
    max_queries: int | None = None
    timeout: str = "10"
    exit_code: int = -1
    stdout: str = ""
    stderr: str = ""
    marker: Path | None = None
    extra_env: dict[str, str] = field(default_factory=dict[str, str])


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given(parsers.parse("a workspace with a {n:d}-case sealed holdout vault"))
def sealed_vault(world: World, n: int) -> None:
    world.vault = write_vault(world.tmp / "vault.jsonl", n)
    world.cache = world.tmp / "cache.sqlite"
    world.state = world.tmp / "queries.sqlite"


def _set_baseline(world: World) -> None:
    script = write_script(world.tmp, "baseline.py", BASELINE_SCRIPT)
    world.baseline = python_command(script)


@given("a failing baseline command and an improving candidate command")
def improving_pair(world: World) -> None:
    _set_baseline(world)
    world.candidate = python_command(
        write_script(world.tmp, "candidate.py", CANDIDATE_SCRIPT)
    )


@given("a failing baseline command")
def baseline_only(world: World) -> None:
    _set_baseline(world)


@given("a candidate command that is a shell metacharacter touch")
def shell_candidate(world: World) -> None:
    world.marker = world.tmp / "PWNED_SHELL_MARKER"
    world.candidate = f"; touch {world.marker}"


@given("a failing baseline command and a hanging candidate command")
def hanging_candidate(world: World) -> None:
    _set_baseline(world)
    hang = write_script(world.tmp, "hang.py", TIMEOUT_SCRIPT)
    world.candidate = python_command(hang)


@given("a failing baseline command and a crashing candidate command")
def crashing_candidate(world: World) -> None:
    _set_baseline(world)
    crash = write_script(world.tmp, "crash.py", CRASH_SCRIPT)
    world.candidate = python_command(crash)


@given("a candidate that dumps its environment")
def env_dump_candidate(world: World) -> None:
    _set_baseline(world)
    dump = write_script(world.tmp, "env_dump.py", ENV_DUMP_SCRIPT)
    world.candidate = python_command(dump)


@given(parsers.parse("a gate policy requiring {n:d} holdout cases"))
def gate_policy(world: World, n: int) -> None:
    world.config = write_policy(world.tmp / "gate.toml", min_cases=n)


@given("parent process secrets for HMAC, vault path, and API tokens")
def parent_secrets(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RANDI_HMAC_KEY", "super-secret-hmac")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GATE_HOLDOUT_PATH", str(world.tmp / "hidden-vault.jsonl"))
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
    world.extra_env["secrets"] = "set"


@given(parsers.parse("a holdout query budget of {n:d}"))
def query_budget(world: World, n: int) -> None:
    world.max_queries = n


@when("I run the trusted gate")
def run_trusted_gate(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run(world, capsys)


@when("I run the trusted gate again")
def run_trusted_gate_again(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run(world, capsys)


@when("I run the trusted gate with a short timeout")
def run_trusted_gate_short_timeout(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.timeout = "0.2"
    _run(world, capsys)


@when("I change the candidate script contents")
def change_candidate(world: World) -> None:
    script = world.tmp / "candidate.py"
    mutated = script.read_text(encoding="utf-8") + "\n# mutated\n"
    script.write_text(mutated, encoding="utf-8")


@then(parsers.parse("the exit code is {code:d}"))
def exit_code_is(world: World, code: int) -> None:
    assert world.exit_code == code


@then("the exit code is 0 or 10")
def exit_code_ok_or_inconclusive(world: World) -> None:
    assert world.exit_code in {0, 10}


@then(parsers.parse('the report decision is "{decision}"'))
def report_decision(world: World, decision: str) -> None:
    assert decision in world.stdout


@then("reports and errors contain no holdout text or candidate output")
def zero_leak(world: World) -> None:
    blob = world.stdout + world.stderr
    assert HOLDOUT_PHRASE not in blob
    assert CANDIDATE_STDERR not in blob
    assert "UNIQUE_HOLDOUT" not in blob


@then(parsers.parse("the vault query count is {count:d}"))
def query_count_is(world: World, count: int) -> None:
    assert world.state is not None
    conn = sqlite3.connect(world.state)
    try:
        row = conn.execute(
            "SELECT query_count FROM query_state WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert int(row[0]) == count


@then(parsers.parse("the candidate invocation count stays at {count:d}"))
def invocation_stays(world: World, count: int) -> None:
    path = world.tmp / "invocations.txt"
    assert int(path.read_text(encoding="utf-8")) == count


@then(parsers.parse("the candidate invocation count is {count:d}"))
def invocation_is(world: World, count: int) -> None:
    path = world.tmp / "invocations.txt"
    assert int(path.read_text(encoding="utf-8")) == count


@then("the candidate environment dump has no parent secrets")
def env_has_no_secrets(world: World) -> None:
    dumped = json.loads((world.tmp / "env.json").read_text(encoding="utf-8"))
    blob = json.dumps(dumped)
    assert "super-secret-hmac" not in blob
    assert "sk-test" not in blob
    assert "aws-secret" not in blob
    assert "RANDI_HMAC_KEY" not in dumped
    assert "OPENAI_API_KEY" not in dumped
    assert "GATE_HOLDOUT_PATH" not in dumped
    assert "AWS_SECRET_ACCESS_KEY" not in dumped


@then("the shell marker file does not exist")
def no_marker(world: World) -> None:
    assert world.marker is not None
    assert not world.marker.exists()


@then("the error does not contain holdout text or case ids")
def budget_error_is_content_free(world: World) -> None:
    blob = world.stdout + world.stderr
    assert HOLDOUT_PHRASE not in blob
    assert "h-0" not in blob
    assert "h-1" not in blob
    assert "query budget exceeded" in world.stderr


@then("the report records candidate infrastructure errors")
def infra_errors(world: World) -> None:
    assert "INCONCLUSIVE" in world.stdout or "INFRA_ERROR" in world.stdout
    assert HOLDOUT_PHRASE not in world.stdout


def _run(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.vault is not None
    assert world.config is not None
    assert world.cache is not None
    assert world.state is not None
    argv = [
        "run",
        "--vault",
        str(world.vault),
        "--query-state",
        str(world.state),
        "--baseline",
        world.baseline,
        "--candidate",
        world.candidate,
        "--config",
        str(world.config),
        "--cache",
        str(world.cache),
        "--timeout",
        world.timeout,
        "--format",
        "markdown",
    ]
    if world.max_queries is not None:
        argv.extend(["--max-queries", str(world.max_queries)])
    world.exit_code = main(argv)
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err
