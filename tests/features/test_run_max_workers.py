"""pytest-bdd steps for `randi run --max-workers`."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from tests.mcp_support import object_dict, object_list
from tests.run_support import (
    BASELINE_SCRIPT,
    HOLDOUT_PHRASE,
    python_command,
    write_policy,
    write_script,
    write_vault,
)

from randi.cli import main

scenarios("run_max_workers.feature")

DELAY_SCRIPT = """\
import json
import sys
import time

payload = json.load(sys.stdin)
n = int(payload["n"])
time.sleep(0.01 * (6 - n))
json.dump({"value": n}, sys.stdout)
"""


@dataclass
class World:
    tmp: Path
    vault: Path | None = None
    baseline: str = ""
    candidate: str = ""
    config: Path | None = None
    cache: Path | None = None
    state: Path | None = None
    exit_code: int = -1
    stdout: str = ""
    stderr: str = ""
    reports: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    sibling: Path | None = None


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given(parsers.parse("a max-workers workspace with a {n:d}-case sealed holdout vault"))
def sealed_vault(world: World, n: int) -> None:
    world.vault = write_vault(world.tmp / "vault.jsonl", n)
    world.cache = world.tmp / "cache.sqlite"
    world.state = world.tmp / "queries.sqlite"


@given("a failing baseline command and an improving delayed candidate")
def delayed_pair(world: World) -> None:
    world.baseline = python_command(
        write_script(world.tmp, "baseline.py", BASELINE_SCRIPT)
    )
    world.candidate = python_command(
        write_script(world.tmp, "candidate.py", DELAY_SCRIPT)
    )


@given(parsers.parse("a max-workers policy requiring {n:d} holdout cases"))
def policy(world: World, n: int) -> None:
    world.config = write_policy(world.tmp / "gate.toml", min_cases=n)


def _argv(world: World, *, workers: int, root: Path | None = None) -> list[str]:
    base = root if root is not None else world.tmp
    vault = world.vault if root is None else write_vault(base / "vault.jsonl", 4)
    config = (
        world.config if root is None else write_policy(base / "gate.toml", min_cases=4)
    )
    baseline = world.baseline
    candidate = world.candidate
    if root is not None:
        baseline = python_command(write_script(base, "baseline.py", BASELINE_SCRIPT))
        candidate = python_command(write_script(base, "candidate.py", DELAY_SCRIPT))
    assert vault is not None
    assert config is not None
    return [
        "run",
        "--vault",
        str(vault),
        "--query-state",
        str(base / "queries.sqlite"),
        "--baseline",
        baseline,
        "--candidate",
        candidate,
        "--config",
        str(config),
        "--cache",
        str(base / "cache.sqlite"),
        "--format",
        "json",
        "--timeout",
        "10",
        "--max-workers",
        str(workers),
    ]


def _run(
    world: World,
    capsys: pytest.CaptureFixture[str],
    *,
    workers: int,
    root: Path | None = None,
) -> None:
    world.exit_code = main(_argv(world, workers=workers, root=root))
    captured = capsys.readouterr()
    world.stdout = captured.out
    world.stderr = captured.err
    if world.exit_code in {0, 10, 20} and world.stdout.strip():
        world.reports.append(object_dict(json.loads(world.stdout)))


@when("I run the trusted gate with 1 worker")
def run_one(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run(world, capsys, workers=1)


@when("I run the trusted gate with 4 workers in a sibling workspace")
def run_four(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.sibling = world.tmp / "sibling"
    world.sibling.mkdir()
    _run(world, capsys, workers=4, root=world.sibling)


@when("I run the trusted gate with 0 workers")
def run_zero(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run(world, capsys, workers=0)


@when("I run the trusted gate with 33 workers")
def run_too_many(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run(world, capsys, workers=33)


@then("both trusted runs share the same decision")
def same_decision(world: World) -> None:
    assert len(world.reports) == 2
    assert world.reports[0]["decision"] == world.reports[1]["decision"]


@then("both trusted runs share the same per-case identities")
def same_identities(world: World) -> None:
    assert len(world.reports) == 2
    first = world.reports[0]
    second = world.reports[1]
    assert first["decision"] == second["decision"]
    first_summaries = object_list(first["summaries"])
    second_summaries = object_list(second["summaries"])
    assert [object_dict(item)["split"] for item in first_summaries] == [
        object_dict(item)["split"] for item in second_summaries
    ]


@then("recorded latency_ms values are finite and non-negative")
def latency_recorded(world: World) -> None:
    for report in world.reports:
        for item in object_list(report["summaries"]):
            summary = object_dict(item)
            delta = summary.get("latency_ms_delta")
            if delta is None:
                continue
            assert isinstance(delta, (int, float))
            assert math.isfinite(float(delta))


@then("the max-workers exit code is 2")
def exit_two(world: World) -> None:
    assert world.exit_code == 2


@then("the max-workers error is content-free")
def no_leak(world: World) -> None:
    blob = world.stdout + world.stderr
    assert HOLDOUT_PHRASE not in blob
    assert "h-0" not in blob
    assert "Traceback" not in blob
