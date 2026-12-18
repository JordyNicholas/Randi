"""pytest-bdd steps for GitHub Action, fork policy, and GitHubReporter."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from tests.adapters.test_github_reporter import FakeHttp, sample_gate_report

from randi.adapters.github_action import INCONCLUSIVE_WARNING, map_cli_exit
from randi.adapters.github_reporter import (
    STICKY_MARKER,
    GitHubHttpResponse,
    GitHubReporter,
    check_run_conclusion,
)
from randi.application.fork_policy import ForkPolicyResult, evaluate_fork_policy
from randi.domain.models import GateReport

scenarios("github_action_and_policy.feature")

IMMUTABLE = "cccccccccccccccccccccccccccccccccccccccc"
IMMUTABLE_SHA256 = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"


@dataclass
class World:
    event_name: str = ""
    payload: dict[str, object] = field(default_factory=dict[str, object])
    policy: ForkPolicyResult | None = None
    report: GateReport | None = None
    tmp: Path | None = None
    summary: Path | None = None
    http: FakeHttp | None = None
    job_exit: int | None = None
    warning: str | None = None


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given("a GitHub pull_request event from a fork")
def fork_pr(world: World) -> None:
    world.event_name = "pull_request"
    world.payload = {
        "pull_request": {
            "head": {
                "sha": IMMUTABLE,
                "repo": {"full_name": "alice/randi", "fork": True},
            },
            "base": {"repo": {"full_name": "JordyNicholas/Randi"}},
        }
    }


@given("a GitHub pull_request_target event with an untrusted checkout")
def pr_target(world: World) -> None:
    world.event_name = "pull_request_target"
    world.payload = {
        "pull_request": {
            "head": {
                "sha": IMMUTABLE,
                "repo": {"full_name": "alice/randi", "fork": True},
            },
            "base": {"repo": {"full_name": "JordyNicholas/Randi"}},
        }
    }


@given(parsers.parse('a GitHub workflow_dispatch event pinned to "{ref}"'))
def dispatch_ref(world: World, ref: str) -> None:
    world.event_name = "workflow_dispatch"
    world.payload = {"inputs": {"commit_sha": ref}}


@given("a GitHub workflow_dispatch event pinned to a 40-character commit SHA")
def dispatch_sha(world: World) -> None:
    world.event_name = "workflow_dispatch"
    world.payload = {"inputs": {"commit_sha": IMMUTABLE}}


@given("a GitHub workflow_dispatch event pinned to a 64-character commit SHA")
def dispatch_sha256(world: World) -> None:
    world.event_name = "workflow_dispatch"
    world.payload = {"inputs": {"commit_sha": IMMUTABLE_SHA256}}


@when("the fork policy is evaluated")
def eval_policy(world: World) -> None:
    world.policy = evaluate_fork_policy(world.event_name, world.payload)


@then("holdout execution is denied")
def denied(world: World) -> None:
    assert world.policy is not None
    assert world.policy.allowed is False


@then("holdout execution is allowed")
def allowed(world: World) -> None:
    assert world.policy is not None
    assert world.policy.allowed is True


@given("a gate report with untrusted metadata")
def gate_report(world: World) -> None:
    world.report = sample_gate_report()


@when("the GitHub reporter writes the step summary")
def write_summary(world: World) -> None:
    assert world.tmp is not None
    assert world.report is not None
    world.summary = world.tmp / "summary.md"
    GitHubReporter(summary_path=world.summary).write_summary(world.report)


@then("the summary file contains the sticky marker")
def summary_marker(world: World) -> None:
    assert world.summary is not None
    assert STICKY_MARKER in world.summary.read_text(encoding="utf-8")


@then("the summary leaks no holdout or candidate text")
def summary_zero_leak(world: World) -> None:
    assert world.summary is not None
    text = world.summary.read_text(encoding="utf-8")
    assert "SEALED_HOLDOUT_SECRET_CASE" not in text
    assert "raw-holdout-error-SHOULD-NOT-LEAK" not in text


@given("no existing sticky comment")
def no_comment(world: World) -> None:
    world.http = FakeHttp(
        [
            GitHubHttpResponse(status=200, body=b"[]"),
            GitHubHttpResponse(status=201, body=b'{"id": 1}'),
        ]
    )


@given("an existing sticky comment")
def existing_comment(world: World) -> None:
    body = json.dumps(
        [
            {
                "id": 44,
                "body": f"{STICKY_MARKER}\nprev",
                "user": {"type": "Bot", "login": "github-actions[bot]"},
            }
        ]
    ).encode("utf-8")
    world.http = FakeHttp(
        [
            GitHubHttpResponse(status=200, body=body),
            GitHubHttpResponse(status=200, body=b'{"id": 44}'),
        ]
    )


@when("the GitHub reporter upserts a sticky comment")
def upsert(world: World) -> None:
    assert world.http is not None
    assert world.report is not None
    GitHubReporter(
        token="ghs_test-token-must-never-leak",
        repository="JordyNicholas/Randi",
        pr_number=9,
        http=world.http,
        sticky_comment=True,
    ).upsert_sticky_comment(world.report)


@then("a new issue comment is created with the sticky marker")
def created(world: World) -> None:
    assert world.http is not None
    assert world.http.calls[1][0] == "POST"
    payload = json.loads(world.http.calls[1][2] or b"{}")
    assert STICKY_MARKER in payload["body"]


@then("the existing issue comment is patched")
def patched(world: World) -> None:
    assert world.http is not None
    assert world.http.calls[1][0] == "PATCH"
    assert world.http.calls[1][1].endswith("/issues/comments/44")


@when("Check Run conclusions are mapped")
def map_conclusions(world: World) -> None:
    del world


@then("APPROVE is success, INCONCLUSIVE is neutral, and BLOCK is failure")
def conclusions() -> None:
    assert check_run_conclusion("APPROVE", strict=False) == "success"
    assert check_run_conclusion("INCONCLUSIVE", strict=False) == "neutral"
    assert check_run_conclusion("BLOCK", strict=False) == "failure"


@then("INCONCLUSIVE is failure when strict is true")
def strict_inconclusive() -> None:
    assert check_run_conclusion("INCONCLUSIVE", strict=True) == "failure"


@when(parsers.parse("the GitHub Action maps CLI exit {code:d}"))
def map_exit(world: World, code: int) -> None:
    outcome = map_cli_exit(code, strict=False)
    world.job_exit = outcome.job_exit
    world.warning = outcome.warning


@when("the GitHub Action maps CLI exit 10 with strict true")
def map_exit_strict(world: World) -> None:
    outcome = map_cli_exit(10, strict=True)
    world.job_exit = outcome.job_exit
    world.warning = outcome.warning


@then("the Actions job succeeds without a warning")
def job_ok(world: World) -> None:
    assert world.job_exit == 0
    assert world.warning is None


@then("the Actions job succeeds with an INCONCLUSIVE warning")
def job_warn(world: World) -> None:
    assert world.job_exit == 0
    assert world.warning == INCONCLUSIVE_WARNING


@then("the Actions job fails with an INCONCLUSIVE warning")
def job_fail_warn(world: World) -> None:
    assert world.job_exit == 1
    assert world.warning == INCONCLUSIVE_WARNING


@then("the Actions job fails without a warning")
def job_fail(world: World) -> None:
    assert world.job_exit == 1
    assert world.warning is None
