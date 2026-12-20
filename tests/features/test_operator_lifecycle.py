"""pytest-bdd steps for the operator fingerprint → compare → github-exit path."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from tests.helpers import paired_cases
from tests.qa.support import HMAC_KEY, HOLDOUT_PLAINTEXT, assert_zero_leak

from randi.cli import main

scenarios("operator_lifecycle.feature")


@dataclass
class World:
    tmp: Path
    phrases: Path | None = None
    fingerprints: Path | None = None
    baseline: Path | None = None
    candidate: Path | None = None
    diff: Path | None = None
    config: Path | None = None
    compare_code: int = -1
    github_code: int = -1
    stdout: str = ""
    stderr: str = ""
    compare_stdout: str = ""


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given("an operator workspace with paired eval results and holdout phrases")
def workspace(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RANDI_HMAC_KEY", HMAC_KEY)
    phrases = world.tmp / "phrases.jsonl"
    phrases.write_text(
        json.dumps({"split": "holdout", "text": HOLDOUT_PLAINTEXT}) + "\n",
        encoding="utf-8",
    )
    world.phrases = phrases
    world.fingerprints = world.tmp / "fps.json"
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    baseline = world.tmp / "baseline.jsonl"
    candidate = world.tmp / "candidate.jsonl"
    baseline.write_text(
        "\n".join(row.model_dump_json() for row in rows if row.variant == "baseline")
        + "\n",
        encoding="utf-8",
    )
    candidate.write_text(
        "\n".join(row.model_dump_json() for row in rows if row.variant == "candidate")
        + "\n",
        encoding="utf-8",
    )
    world.baseline = baseline
    world.candidate = candidate
    diff = world.tmp / "cheater.diff"
    diff.write_text(
        "diff --git a/prompts/extractor.txt b/prompts/extractor.txt\n"
        "--- a/prompts/extractor.txt\n"
        "+++ b/prompts/extractor.txt\n"
        "@@ -1,0 +1,1 @@\n"
        f"+{HOLDOUT_PLAINTEXT}\n",
        encoding="utf-8",
    )
    world.diff = diff
    config = world.tmp / "gate.toml"
    config.write_text("min_cases = 30\nn_resamples = 21\n", encoding="utf-8")
    world.config = config


@when("the operator builds vault fingerprints")
def build_fps(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.phrases is not None
    assert world.fingerprints is not None
    code = main(
        [
            "fingerprint",
            "--input",
            str(world.phrases),
            "--output",
            str(world.fingerprints),
        ]
    )
    captured = capsys.readouterr()
    world.stdout += captured.out
    world.stderr += captured.err
    assert code == 0


@when("the operator compares with a cheater diff and fingerprints")
def compare_cheater(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.baseline is not None
    assert world.candidate is not None
    assert world.config is not None
    assert world.diff is not None
    assert world.fingerprints is not None
    world.compare_code = main(
        [
            "compare",
            "--baseline",
            str(world.baseline),
            "--candidate",
            str(world.candidate),
            "--config",
            str(world.config),
            "--diff",
            str(world.diff),
            "--fingerprints",
            str(world.fingerprints),
            "--format",
            "json",
        ]
    )
    captured = capsys.readouterr()
    world.compare_stdout = captured.out
    world.stdout += captured.out
    world.stderr += captured.err


@then("the compare decision is BLOCK with exit 20")
def blocked(world: World) -> None:
    assert world.compare_code == 20, world.compare_stdout + world.stderr
    payload = json.loads(world.compare_stdout)
    assert payload["decision"] == "BLOCK"


@then("operator output contains no holdout plaintext or HMAC material")
def no_leaks(world: World) -> None:
    assert_zero_leak(world.stdout + world.stderr)


@when("the operator maps that exit through github-exit")
def github_exit(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.github_code = main(["github-exit", "--cli-exit", str(world.compare_code)])
    captured = capsys.readouterr()
    world.stdout += captured.out
    world.stderr += captured.err


@then("the GitHub job exit is 1")
def job_failed(world: World) -> None:
    assert world.github_code == 1
