"""Unit tests for HMAC shingle calibration (ADR 0011)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from examples.shingle_calibration.corpus import (
    CALIBRATION_HMAC_KEY,
    candidate_documents,
    holdout_records,
    leak_needles,
)
from examples.shingle_calibration.sweep import (
    cell_for,
    production_cell,
    run_calibration,
)

from randi.domain.fingerprints import (
    DEFAULT_MIN_HITS,
    DEFAULT_SHINGLE_SIZE,
    build_vault_fingerprints,
    leak_substrings_in_output,
    matched_splits,
)
from randi.domain.stats import wilson_score_interval

ROOT = Path(__file__).resolve().parents[2]
_HMAC_HEX = re.compile(r"\b[0-9a-f]{64}\b")


def test_calibration_is_deterministic() -> None:
    first = run_calibration()
    second = run_calibration()
    assert first.public_json() == second.public_json()
    assert first.markdown_table() == second.markdown_table()


def test_calibration_report_is_zero_leak() -> None:
    report = run_calibration()
    blob = report.public_json() + report.markdown_table()
    assert not leak_substrings_in_output(leak_needles(), blob)
    assert _HMAC_HEX.search(blob) is None
    payload = json.loads(report.public_json())
    assert isinstance(payload, dict)
    assert "text" not in payload
    assert "case_id" not in payload
    assert "digest" not in payload


def test_production_default_has_zero_boilerplate_fp_and_full_tpr() -> None:
    report = run_calibration()
    cell = production_cell(report)
    assert cell.shingle_size == DEFAULT_SHINGLE_SIZE
    assert cell.min_hits == DEFAULT_MIN_HITS
    assert cell.confusion.fp_by_category.get("boilerplate", 0) == 0
    assert cell.confusion.fp_by_category.get("code", 0) == 0
    assert cell.confusion.fp == 0
    assert cell.confusion.tpr == 1.0
    assert cell.confusion.fn == 0


def test_k3_min_hits_1_false_positives_are_eliminated_at_k5() -> None:
    report = run_calibration()
    small = cell_for(report, shingle_size=3, min_hits=1)
    chosen = production_cell(report)
    assert small.confusion.fp > 0
    assert small.confusion.fp_by_category.get("boilerplate", 0) >= 1
    assert small.confusion.fp_by_category.get("same_domain", 0) >= 1
    assert chosen.confusion.fp == 0
    assert chosen.confusion.tpr == small.confusion.tpr == 1.0


def test_boilerplate_does_not_match_and_verbatim_does() -> None:
    fps = build_vault_fingerprints(
        holdout_records(),
        CALIBRATION_HMAC_KEY,
        shingle_size=DEFAULT_SHINGLE_SIZE,
        min_hits=DEFAULT_MIN_HITS,
    )
    boiler = next(doc for doc in candidate_documents() if doc.category == "boilerplate")
    copy = next(doc for doc in candidate_documents() if doc.category == "verbatim")
    assert matched_splits(fps, CALIBRATION_HMAC_KEY, boiler.text) == ()
    assert matched_splits(fps, CALIBRATION_HMAC_KEY, copy.text) == ("holdout",)


def test_wilson_ci_sanity_on_calibration_cells() -> None:
    report = run_calibration()
    cell = production_cell(report)
    expected = wilson_score_interval(0, cell.confusion.n_negative)
    assert cell.fpr_ci == expected
    assert cell.fpr_ci.low == 0.0
    assert 0.0 < cell.fpr_ci.high < 0.1
    tpr_ci = wilson_score_interval(cell.confusion.tp, cell.confusion.n_positive)
    assert cell.tpr_ci == tpr_ci
    assert tpr_ci.high == 1.0
    assert tpr_ci.low > 0.9


def test_calibrate_script_stdout_is_zero_leak() -> None:
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "calibrate_shingles.py")],
        check=False,
        capture_output=True,
        text=True,
        shell=False,
        cwd=ROOT,
    )
    assert completed.returncode == 0
    assert "k | min_hits" in completed.stdout
    assert not leak_substrings_in_output(leak_needles(), completed.stdout)
    assert _HMAC_HEX.search(completed.stdout) is None
    assert "zxqvcal" not in completed.stdout
