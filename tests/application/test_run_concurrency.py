"""Bounded --max-workers concurrency: deterministic order, latency, fail-closed."""

from __future__ import annotations

import json
import math
import threading
import time
from collections.abc import Sequence
from pathlib import Path

import pytest
from tests.run_support import (
    BASELINE_SCRIPT,
    ENV_DUMP_SCRIPT,
    HOLDOUT_PHRASE,
    python_argv,
    write_script,
    write_vault,
)

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.json_scorer import JsonExactScorer
from randi.adapters.sqlite_cache import SqliteCache
from randi.adapters.subprocess_runner import SubprocessAppRunner
from randi.application.orchestrator import require_max_workers, run_trusted
from randi.domain.digests import sha256_json
from randi.domain.errors import ContractError
from randi.domain.infra import CACHE_SCHEMA_VERSION
from randi.domain.models import Policy
from randi.ports import InvocationOutcome

DELAY_SCRIPT = """\
import json
import sys
import time

payload = json.load(sys.stdin)
n = int(payload["n"])
time.sleep(0.02 * (6 - n))
json.dump({"value": n}, sys.stdout)
"""

COST_SCRIPT = """\
import json
import sys

payload = json.load(sys.stdin)
json.dump({"value": payload["n"]}, sys.stdout)
"""


def _stack(
    tmp_path: Path,
    *,
    n: int,
    candidate_src: str,
) -> tuple[JsonlHoldoutVault, SubprocessAppRunner, SqliteCache, list[str], list[str]]:
    vault = JsonlHoldoutVault(
        write_vault(tmp_path / "vault.jsonl", n),
        tmp_path / "state.sqlite",
    )
    runner = SubprocessAppRunner(timeout_seconds=10, max_output_bytes=65536)
    cache = SqliteCache(tmp_path / "cache.sqlite")
    baseline = python_argv(write_script(tmp_path, "baseline.py", BASELINE_SCRIPT))
    candidate = python_argv(write_script(tmp_path, "candidate.py", candidate_src))
    return vault, runner, cache, baseline, candidate


def test_require_max_workers_bounds() -> None:
    assert require_max_workers(1) == 1
    assert require_max_workers(32) == 32
    with pytest.raises(ContractError, match="max-workers"):
        require_max_workers(0)
    with pytest.raises(ContractError, match="max-workers"):
        require_max_workers(33)
    with pytest.raises(ContractError, match="max-workers"):
        require_max_workers(True)  # type: ignore[arg-type]


def test_max_workers_matches_sequential_verdict_and_case_order(tmp_path: Path) -> None:
    policy = Policy(min_cases=4, n_resamples=21)
    identities: list[list[tuple[str, str, int, bool | None]]] = []
    decisions: list[str] = []
    for workers, folder in ((1, "w1"), (4, "w4")):
        root = tmp_path / folder
        root.mkdir()
        vault, runner, cache, baseline, candidate = _stack(
            root, n=4, candidate_src=DELAY_SCRIPT
        )
        report = run_trusted(
            vault=vault,
            runner=runner,
            scorer=JsonExactScorer(),
            cache=cache,
            baseline_argv=baseline,
            candidate_argv=candidate,
            k=1,
            policy=policy,
            max_workers=workers,
        )
        decisions.append(report.decision)
        scorer_digest = JsonExactScorer().scorer_digest()
        found: list[tuple[str, str, int, bool | None]] = []
        latencies: list[float] = []
        for case in vault.load_cases():
            for _variant, argv in (("baseline", baseline), ("candidate", candidate)):
                loaded = cache.get(
                    case_digest=vault.case_digest(case),
                    runner_digest=runner.runner_digest(argv),
                    scorer_digest=scorer_digest,
                    trial_index=0,
                    schema_version=CACHE_SCHEMA_VERSION,
                )
                assert loaded is not None
                found.append(
                    (loaded.case_id, loaded.variant, loaded.trial, loaded.passed)
                )
                assert loaded.latency_ms is not None
                assert math.isfinite(loaded.latency_ms)
                assert loaded.latency_ms >= 0
                latencies.append(loaded.latency_ms)
                assert loaded.cost_usd is None
        identities.append(sorted(found))
        assert latencies
        assert all(item >= 0 for item in latencies)
    assert decisions[0] == decisions[1]
    assert identities[0] == identities[1]


def test_max_workers_records_latency_ms(tmp_path: Path) -> None:
    vault, runner, cache, baseline, candidate = _stack(
        tmp_path, n=2, candidate_src=COST_SCRIPT
    )
    run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=Policy(min_cases=2, n_resamples=21),
        max_workers=2,
    )
    loaded = cache.get(
        case_digest=vault.case_digest(vault.load_cases()[0]),
        runner_digest=runner.runner_digest(candidate),
        scorer_digest=JsonExactScorer().scorer_digest(),
        trial_index=0,
        schema_version=CACHE_SCHEMA_VERSION,
    )
    assert loaded is not None
    assert loaded.latency_ms is not None
    assert loaded.latency_ms >= 0
    assert math.isfinite(loaded.latency_ms)


class _CostRunner:
    def __init__(self, inner: SubprocessAppRunner, cost: float | None) -> None:
        self._inner = inner
        self._cost = cost

    def invoke(self, argv: Sequence[str], stdin: bytes) -> InvocationOutcome:
        outcome = self._inner.invoke(argv, stdin)
        return InvocationOutcome(
            returncode=outcome.returncode,
            timed_out=outcome.timed_out,
            truncated=outcome.truncated,
            stdout=outcome.stdout,
            stderr=outcome.stderr,
            latency_ms=outcome.latency_ms,
            cost_usd=self._cost,
        )

    def runner_digest(self, argv: Sequence[str]) -> str:
        return self._inner.runner_digest(argv)


class _FailFastRunner:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._lock = threading.Lock()

    def invoke(self, argv: Sequence[str], stdin: bytes) -> InvocationOutcome:
        label = argv[0] if argv else ""
        with self._lock:
            self.calls.append(label)
        payload = json.loads(stdin.decode("utf-8"))
        n = int(payload["n"])
        if n == 2:
            raise RuntimeError(f"{HOLDOUT_PHRASE} boom")
        time.sleep(0.3)
        return InvocationOutcome(
            returncode=0,
            timed_out=False,
            truncated=False,
            stdout=json.dumps({"value": n}).encode("utf-8"),
            stderr=b"",
            latency_ms=1.0,
        )

    def runner_digest(self, argv: Sequence[str]) -> str:
        del argv
        return sha256_json("fail-fast")


def test_max_workers_strips_invalid_cost_usd(tmp_path: Path) -> None:
    for cost in (math.nan, math.inf, -1.0, 0.05):
        root = tmp_path / f"cost-{cost}"
        root.mkdir()
        vault, inner, cache, baseline, candidate = _stack(
            root, n=2, candidate_src=COST_SCRIPT
        )
        runner = _CostRunner(inner, cost)
        run_trusted(
            vault=vault,
            runner=runner,
            scorer=JsonExactScorer(),
            cache=cache,
            baseline_argv=baseline,
            candidate_argv=candidate,
            k=1,
            policy=Policy(min_cases=2, n_resamples=21),
            max_workers=2,
        )
        loaded = cache.get(
            case_digest=vault.case_digest(vault.load_cases()[0]),
            runner_digest=runner.runner_digest(candidate),
            scorer_digest=JsonExactScorer().scorer_digest(),
            trial_index=0,
            schema_version=CACHE_SCHEMA_VERSION,
        )
        assert loaded is not None
        if cost == 0.05:
            assert loaded.cost_usd == pytest.approx(0.05)
        else:
            assert loaded.cost_usd is None


def test_max_workers_fail_fast_is_content_free(tmp_path: Path) -> None:
    vault = JsonlHoldoutVault(
        write_vault(tmp_path / "vault.jsonl", 4),
        tmp_path / "state.sqlite",
    )
    cache = SqliteCache(tmp_path / "cache.sqlite")
    runner = _FailFastRunner()
    started = time.perf_counter()
    with pytest.raises(ContractError, match="internal error") as caught:
        run_trusted(
            vault=vault,
            runner=runner,
            scorer=JsonExactScorer(),
            cache=cache,
            baseline_argv=["baseline"],
            candidate_argv=["candidate"],
            k=1,
            policy=Policy(min_cases=4, n_resamples=21),
            max_workers=4,
        )
    elapsed = time.perf_counter() - started
    assert elapsed < 1.0
    assert len(runner.calls) < 8
    message = str(caught.value)
    assert HOLDOUT_PHRASE not in message
    assert "boom" not in message
    assert "Traceback" not in message


def test_max_workers_preserves_env_scrub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RANDI_HMAC_KEY", "super-secret-hmac")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    vault, runner, cache, baseline, candidate = _stack(
        tmp_path, n=4, candidate_src=ENV_DUMP_SCRIPT
    )
    run_trusted(
        vault=vault,
        runner=runner,
        scorer=JsonExactScorer(),
        cache=cache,
        baseline_argv=baseline,
        candidate_argv=candidate,
        k=1,
        policy=Policy(min_cases=4, n_resamples=21),
        max_workers=4,
    )
    dumped = (tmp_path / "env.json").read_text(encoding="utf-8")
    assert "super-secret-hmac" not in dumped
    assert "sk-test" not in dumped
    assert HOLDOUT_PHRASE not in dumped
