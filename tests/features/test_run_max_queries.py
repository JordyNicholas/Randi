"""pytest-bdd steps for `randi run --max-queries` exhaustion across invocations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.qa.support import assert_zero_leak
from tests.run_support import (
    BASELINE_SCRIPT,
    CANDIDATE_SCRIPT,
    HOLDOUT_PHRASE,
    python_command,
    write_policy,
    write_script,
    write_vault,
)

from randi.cli import main

scenarios("run_max_queries.feature")


@dataclass
class World:
    tmp: Path
    vault: Path | None = None
    state: Path | None = None
    config: Path | None = None
    baseline: str = ""
    candidate: str = ""
    exit_code: int = -1
    stdout: str = ""
    stderr: str = ""


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given("a sealed vault workspace with max-queries 1")
def workspace(world: World) -> None:
    world.vault = write_vault(world.tmp / "vault.jsonl", 2)
    world.state = world.tmp / "queries.sqlite"
    world.config = write_policy(world.tmp / "gate.toml", min_cases=2)
    world.baseline = python_command(
        write_script(world.tmp, "baseline.py", BASELINE_SCRIPT)
    )
    world.candidate = python_command(
        write_script(world.tmp, "candidate.py", CANDIDATE_SCRIPT)
    )


def _run(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.vault is not None
    assert world.state is not None
    assert world.config is not None
    world.exit_code = main(
        [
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
            "--max-queries",
            "1",
            "--timeout",
            "10",
        ]
    )
    captured = capsys.readouterr()
    world.stdout += captured.out
    world.stderr += captured.err


@when("the operator runs randi run")
def first_run(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run(world, capsys)


@when("the operator runs randi run again")
def second_run(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run(world, capsys)


@then("the trusted run exits 0 or 10")
def first_ok(world: World) -> None:
    assert world.exit_code in {0, 10}


@then("the trusted run exits 2")
def second_fail(world: World) -> None:
    assert world.exit_code == 2


@then("run output contains no holdout plaintext")
def no_holdout(world: World) -> None:
    blob = world.stdout + world.stderr
    assert HOLDOUT_PHRASE not in blob
    assert_zero_leak(blob, extra=(HOLDOUT_PHRASE, "h-0", "h-1"))


@then("the error mentions the query budget")
def mentions_budget(world: World) -> None:
    assert "query budget exceeded" in world.stderr
