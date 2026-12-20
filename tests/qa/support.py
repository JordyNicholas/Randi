"""Shared helpers for QA suites. Synthetic names only; no production holdout."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import cast

from tests.helpers import paired_cases
from tests.mcp_support import object_dict

from randi.adapters.mcp_stdio import McpStdioServer
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import LadderParams, MechanismKind, ThresholdoutParams
from randi.domain.models import Decision, PairedDataset, Policy, Split
from randi.domain.noise import SeededNoise
from randi.domain.paths import MAX_INPUT_BYTES
from randi.domain.sanitize import FORBIDDEN_RESPONSE_KEYS

HOLDOUT_PLAINTEXT = "zxqv holdout ledger nonce w7k2m9 pylor token"
HMAC_KEY = "demo-randi-hmac-key-not-for-production"
HMAC_HEX = re.compile(r"\b[0-9a-f]{64}\b")
TRACEBACK_MARKERS = ("Traceback (most recent call last)", "Traceback")
OVERSIZE_BYTES = MAX_INPUT_BYTES + 1
CF_CHARS = (
    "\u200b",
    "\u200c",
    "\u200d",
    "\ufeff",
    "\u00ad",
    "\u2060",
)
INVISIBLE_NON_CF = (
    "\u034f",
    "\ufe0e",
    "\ufe0f",
    "\U000e0100",
    "\U000e01ef",
)
_DECISION_RANK: dict[Decision, int] = {
    "APPROVE": 0,
    "INCONCLUSIVE": 1,
    "BLOCK": 2,
}


def decision_rank(decision: Decision) -> int:
    return _DECISION_RANK[decision]


def assert_zero_leak(blob: str, *, extra: tuple[str, ...] = ()) -> None:
    lowered = blob.lower()
    assert HOLDOUT_PLAINTEXT not in blob
    assert HMAC_KEY not in blob
    assert HMAC_HEX.search(lowered) is None
    for marker in TRACEBACK_MARKERS:
        assert marker not in blob
    for item in extra:
        assert item not in blob


def write_oversize(path: Path) -> Path:
    path.write_bytes(b"x" * OVERSIZE_BYTES)
    return path


def make_paired(
    n: int,
    *,
    baseline_passed: bool | None = False,
    candidate_passed: bool | None = True,
    split: Split = "holdout",
    is_protected: bool = False,
    k: int = 1,
    prefix: str = "h",
    baseline_error: str | None = None,
    candidate_error: str | None = None,
) -> PairedDataset:
    rows = paired_cases(
        n,
        split=split,
        baseline_passed=baseline_passed,
        candidate_passed=candidate_passed,
        is_protected=is_protected,
        k=k,
        prefix=prefix,
        baseline_error=baseline_error,
        candidate_error=candidate_error,
    )
    return PairedDataset(results=tuple(rows))


def fast_policy(**overrides: object) -> Policy:
    payload: dict[str, object] = {"n_resamples": 21, "min_cases": 1, "seed": 42}
    payload.update(overrides)
    return Policy.model_validate(payload)


def mcp_server(
    tmp: Path,
    *,
    mechanism: MechanismKind = MechanismKind.THRESHOLDOUT,
    max_budget: int = 3,
    holdout_score: float = 0.50,
    threshold: float = 0.05,
    eta: float = 0.05,
    sigma: float = 0.0,
    db_name: str = "budget.sqlite",
) -> McpStdioServer:
    ledger = SqliteBudgetLedger(
        tmp / db_name,
        max_budget=max_budget,
        mechanism=mechanism,
    )
    thresholdout = (
        ThresholdoutParams(threshold=threshold, sigma=sigma)
        if mechanism is MechanismKind.THRESHOLDOUT
        else None
    )
    ladder = LadderParams(eta=eta) if mechanism is MechanismKind.LADDER else None
    return McpStdioServer(
        ledger=ledger,
        holdout_score=holdout_score,
        mechanism=mechanism,
        thresholdout=thresholdout,
        ladder=ladder,
        noise=SeededNoise(seed=42),
        server_version="0.1.0",
    )


def parse_json_lines(raw: bytes) -> list[dict[str, object]]:
    lines = raw.decode("utf-8").splitlines()
    return [object_dict(json.loads(line)) for line in lines if line]


def mapping_has_forbidden_key(payload: object) -> bool:
    if isinstance(payload, dict):
        data = cast(dict[str, object], payload)
        for key, value in data.items():
            if key.lower() in FORBIDDEN_RESPONSE_KEYS:
                return True
            if mapping_has_forbidden_key(value):
                return True
        return False
    if isinstance(payload, list):
        return any(
            mapping_has_forbidden_key(item) for item in cast(list[object], payload)
        )
    return False
