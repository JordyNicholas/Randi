"""Trusted orchestrator: pairing, cache, infra_error, zero-leak CaseResult."""

from __future__ import annotations

import gc
import warnings
from pathlib import Path

from tests.run_support import (
    BASELINE_SCRIPT,
    CANDIDATE_SCRIPT,
    CANDIDATE_STDERR,
    CRASH_SCRIPT,
    HOLDOUT_PHRASE,
    TIMEOUT_SCRIPT,
    python_argv,
    write_script,
    write_vault,
)

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.json_scorer import JsonExactScorer
from randi.adapters.sqlite_cache import SqliteCache
from randi.adapters.subprocess_runner import SubprocessAppRunner
from randi.application.orchestrator import run_trusted
from randi.domain.infra import INFRA_NONZERO_EXIT, INFRA_TIMEOUT
from randi.domain.models import Policy


def _stack(
    tmp_path: Path, *, n: int = 5, candidate_src: str = CANDIDATE_SCRIPT
) -> tuple[JsonlHoldoutVault, SubprocessAppRunner, SqliteCache, list[str], list[str]]:
    vault = JsonlHoldoutVault(
        write_vault(tmp_path / "vault.jsonl", n),
        tmp_path / "state.sqlite",
    )
    runner = SubprocessAppRunner(timeout_seconds=5, max_output_bytes=65536)
    cache = SqliteCache(tmp_path / "cache.sqlite")
    baseline = python_argv(write_script(tmp_path, "baseline.py", BASELINE_SCRIPT))
    candidate = python_argv(write_script(tmp_path, "candidate.py", candidate_src))
    return vault, runner, cache, baseline, candidate


def test_orchestrator_approves_improvement(tmp_path: Path) -> None:
    vault, runner, cache, baseline, candidate = _stack(tmp_path, n=30)
    report = run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=Policy(min_cases=30, n_resamples=21),
    )
    assert report.decision == "APPROVE"
    assert vault.query_count() == 1
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        gc.collect()
        leftover = [
            warning
            for warning in caught
            if issubclass(warning.category, ResourceWarning)
            and "unclosed database" in str(warning.message)
        ]
        assert leftover == []


def test_cache_hit_skips_candidate_process(tmp_path: Path) -> None:
    vault, runner, cache, baseline, candidate = _stack(tmp_path, n=4)
    policy = Policy(min_cases=4, n_resamples=21)
    run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=policy,
    )
    invocations = tmp_path / "invocations.txt"
    first = int(invocations.read_text(encoding="utf-8"))
    run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=policy,
    )
    second = int(invocations.read_text(encoding="utf-8"))
    assert first == 4
    assert second == 4
    assert vault.query_count() == 2


def test_cache_miss_when_candidate_changes(tmp_path: Path) -> None:
    vault, runner, cache, baseline, candidate = _stack(tmp_path, n=3)
    policy = Policy(min_cases=3, n_resamples=21)
    run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=policy,
    )
    Path(candidate[1]).write_text(CANDIDATE_SCRIPT + "\n# changed\n", encoding="utf-8")
    run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=policy,
    )
    count = int((tmp_path / "invocations.txt").read_text(encoding="utf-8"))
    assert count == 6


def test_timeout_is_infra_error_without_holdout_text(tmp_path: Path) -> None:
    vault, runner, cache, baseline, _candidate = _stack(tmp_path, n=2)
    runner = SubprocessAppRunner(timeout_seconds=0.2, max_output_bytes=4096)
    timeout_argv = python_argv(write_script(tmp_path, "timeout.py", TIMEOUT_SCRIPT))
    report = run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=timeout_argv,
        k=1,
        policy=Policy(min_cases=2, n_resamples=21),
    )
    dumped = report.model_dump_json()
    assert HOLDOUT_PHRASE not in dumped
    assert CANDIDATE_STDERR not in dumped
    holdout = next(
        summary for summary in report.summaries if summary.split == "holdout"
    )
    assert holdout.infra_error_rate_candidate == 1.0
    cache_hit = cache.get(
        case_digest=vault.case_digest(vault.load_cases()[0]),
        runner_digest=runner.runner_digest(timeout_argv),
        scorer_digest=JsonExactScorer().scorer_digest(),
        trial_index=0,
        schema_version=1,
    )
    assert cache_hit is not None
    assert cache_hit.error == INFRA_TIMEOUT
    assert cache_hit.passed is None


def test_crash_is_infra_error(tmp_path: Path) -> None:
    vault, runner, cache, baseline, _candidate = _stack(tmp_path, n=2)
    crash = python_argv(write_script(tmp_path, "crash.py", CRASH_SCRIPT))
    report = run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=crash,
        k=1,
        policy=Policy(min_cases=2, n_resamples=21),
    )
    assert HOLDOUT_PHRASE not in report.model_dump_json()
    cached = cache.get(
        case_digest=vault.case_digest(vault.load_cases()[0]),
        runner_digest=runner.runner_digest(crash),
        scorer_digest=JsonExactScorer().scorer_digest(),
        trial_index=0,
        schema_version=1,
    )
    assert cached is not None
    assert cached.error == INFRA_NONZERO_EXIT
    assert not hasattr(cached, "output")
