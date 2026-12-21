"""Smoke tests for the stdlib benchmark harness. No holdout plaintext."""

from __future__ import annotations

import ast
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from tests.qa.support import HMAC_KEY, HOLDOUT_PLAINTEXT, assert_zero_leak

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "benchmark_randi.py"
STDLIB_OR_PROJECT_PREFIXES = (
    "argparse",
    "cProfile",
    "io",
    "json",
    "pstats",
    "subprocess",
    "sys",
    "tempfile",
    "time",
    "tracemalloc",
    "collections",
    "dataclasses",
    "multiprocessing",
    "pathlib",
    "typing",
    "examples",
    "randi",
)


def test_unique_shingle_suite_calls_unique_shingle_digests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import benchmark_randi as bench

    unique_calls = {"n": 0}
    hmac_calls = {"n": 0}
    real_unique = bench.unique_shingle_digests

    def unique_spy(key: bytes, shingles: Sequence[str]) -> tuple[str, ...]:
        unique_calls["n"] += 1
        return real_unique(key, shingles)

    def hmac_spy(*_args: object, **_kwargs: object) -> str:
        hmac_calls["n"] += 1
        raise AssertionError("benchmark must not loop hmac_shingle_digest")

    monkeypatch.setattr(bench, "unique_shingle_digests", unique_spy)
    monkeypatch.setattr(bench, "hmac_shingle_digest", hmac_spy, raising=False)
    monkeypatch.setattr("randi.domain.fingerprints.hmac_shingle_digest", hmac_spy)
    bench._bench_unique_shingles(16, repeats=1)  # type: ignore[reportPrivateUsage]
    assert unique_calls["n"] >= 1
    assert hmac_calls["n"] == 0


def test_measure_warms_up_and_reports_min_median_max() -> None:
    from scripts import benchmark_randi as bench

    calls = {"n": 0}

    def fn() -> None:
        calls["n"] += 1

    median, lo, hi, peak, hotspots = bench._measure(  # type: ignore[reportPrivateUsage]
        fn, repeats=5
    )
    assert calls["n"] == 8
    assert lo <= median <= hi
    assert peak >= 0
    assert isinstance(hotspots, tuple)


def test_benchmark_script_help_mentions_tracemalloc_caveat() -> None:
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    blob = completed.stdout + completed.stderr
    assert completed.returncode == 0
    assert "tracemalloc" in blob.lower()
    assert "holdout plaintext" in blob.lower()
    assert "--quick" in blob
    assert "repeats" in blob.lower()
    assert_zero_leak(blob)
    assert HOLDOUT_PLAINTEXT not in blob
    assert HMAC_KEY not in blob


def test_benchmark_script_uses_stdlib_and_project_imports_only() -> None:
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module.split(".")[0])
    unexpected = sorted(
        name
        for name in names
        if name not in STDLIB_OR_PROJECT_PREFIXES and not name.startswith("_")
    )
    assert unexpected == []


def test_benchmark_script_documents_tracemalloc_python_heap_only() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert "Python heap allocations only" in text
    assert "pydantic_core" in text
    assert "SQLite C heap" in text
    assert HOLDOUT_PLAINTEXT not in text
