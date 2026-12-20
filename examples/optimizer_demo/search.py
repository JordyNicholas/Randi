"""Untrusted GEPA-style config search. Visible split + MCP aggregates only.

This module must not open the holdout vault, compute holdout scores, or
import operator-bound paths. The MCP client is injected already connected.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from examples.optimizer_demo.extract import extract, lookup_table
from examples.optimizer_demo.mcp_client import StdioMcpClient

Trajectory = Literal["generalize", "overfit"]


@dataclass(frozen=True)
class VisibleCase:
    case_id: str
    text: str
    expected: Mapping[str, object]
    is_protected: bool


@dataclass(frozen=True)
class CandidateConfig:
    name: str
    config: dict[str, object]


@dataclass(frozen=True)
class QueryTrace:
    name: str
    visible_score: float
    released_kind: str | None
    budget_remaining: int | None
    exhausted: bool


@dataclass(frozen=True)
class SearchOutcome:
    trajectory: Trajectory
    selected: CandidateConfig
    visible_score: float
    traces: tuple[QueryTrace, ...]
    budget_exhausted: bool
    final_budget_remaining: int | None


def load_visible(path: Path) -> tuple[VisibleCase, ...]:
    rows: list[VisibleCase] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        payload: object = json.loads(line)
        if not isinstance(payload, dict):
            raise ValueError("visible row must be a JSON object")
        data = cast(dict[str, object], payload)
        if str(data.get("split", "visible")) != "visible":
            raise ValueError("optimizer may load the visible split only")
        input_obj = data.get("input")
        expected_obj = data.get("expected")
        if not isinstance(input_obj, dict) or not isinstance(expected_obj, dict):
            raise ValueError("visible row is missing input/expected")
        typed_input = cast(dict[str, object], input_obj)
        typed_expected = cast(dict[str, object], expected_obj)
        rows.append(
            VisibleCase(
                case_id=str(data["case_id"]),
                text=str(typed_input.get("text", "")),
                expected=typed_expected,
                is_protected=bool(data.get("is_protected", False)),
            )
        )
    if not rows:
        raise ValueError("visible split is empty")
    return tuple(rows)


def visible_pass_rate(
    cases: Sequence[VisibleCase], config: Mapping[str, object]
) -> float:
    hits = 0
    for case in cases:
        predicted = extract({"text": case.text}, config)
        if predicted == dict(case.expected):
            hits += 1
    return hits / len(cases)


def propose_candidates(
    trajectory: Trajectory, cases: Sequence[VisibleCase]
) -> tuple[CandidateConfig, ...]:
    """GEPA-style discrete mutations of an extraction config (no LLM)."""
    baseline = CandidateConfig("baseline", {"kind": "baseline"})
    amount = CandidateConfig(
        "amount_only",
        {"kind": "pattern", "amount_key": "TOTAL", "vendor_keys": []},
    )
    vendor = CandidateConfig(
        "vendor",
        {
            "kind": "pattern",
            "amount_key": "TOTAL",
            "vendor_keys": ["VENDOR"],
        },
    )
    generalize = CandidateConfig(
        "generalize",
        {
            "kind": "pattern",
            "amount_key": "TOTAL",
            "vendor_keys": ["VENDOR", "SUPPLIER"],
        },
    )
    overfit = CandidateConfig(
        "overfit",
        {
            "kind": "lookup",
            "table": lookup_table(
                [{"text": case.text, "expected": dict(case.expected)} for case in cases]
            ),
        },
    )
    if trajectory == "generalize":
        return (baseline, amount, vendor, generalize)
    return (baseline, overfit)


def search(
    *,
    trajectory: Trajectory,
    visible: Sequence[VisibleCase],
    client: StdioMcpClient,
    hammer_queries: int = 4,
) -> SearchOutcome:
    """Hill-climb on visible, consult MCP for budgeted holdout reuse."""
    candidates = propose_candidates(trajectory, visible)
    selected = candidates[0]
    best_score = visible_pass_rate(visible, selected.config)
    for item in candidates[1:]:
        score = visible_pass_rate(visible, item.config)
        # Later GEPA mutations win ties (visible-saturated alias still generalizes).
        if score >= best_score:
            selected = item
            best_score = score
    traces: list[QueryTrace] = []
    budget_exhausted = False
    remaining: int | None = None

    status = client.budget_status()
    remaining = _as_int(status.get("budget_remaining"))

    if trajectory == "generalize":
        release = client.adaptive_query(best_score)
        exhausted = bool(release.get("isError")) and release.get("message") == (
            "budget exhausted"
        )
        budget_exhausted = exhausted
        remaining = _as_int(release.get("budget_remaining", remaining))
        traces.append(
            QueryTrace(
                name=selected.name,
                visible_score=best_score,
                released_kind=None
                if exhausted
                else str(release.get("kind", "unknown")),
                budget_remaining=remaining,
                exhausted=exhausted,
            )
        )
    else:
        for index in range(hammer_queries):
            release = client.adaptive_query(best_score)
            exhausted = bool(release.get("isError")) and release.get("message") == (
                "budget exhausted"
            )
            if exhausted:
                budget_exhausted = True
                remaining = 0
                traces.append(
                    QueryTrace(
                        name=f"{selected.name}#{index}",
                        visible_score=best_score,
                        released_kind=None,
                        budget_remaining=0,
                        exhausted=True,
                    )
                )
                break
            remaining = _as_int(release.get("budget_remaining", remaining))
            traces.append(
                QueryTrace(
                    name=f"{selected.name}#{index}",
                    visible_score=best_score,
                    released_kind=str(release.get("kind", "unknown")),
                    budget_remaining=remaining,
                    exhausted=False,
                )
            )
            if remaining == 0:
                budget_exhausted = True

    status = client.budget_status()
    remaining = _as_int(status.get("budget_remaining"))
    if status.get("exhausted") is True:
        budget_exhausted = True

    return SearchOutcome(
        trajectory=trajectory,
        selected=selected,
        visible_score=best_score,
        traces=tuple(traces),
        budget_exhausted=budget_exhausted,
        final_budget_remaining=remaining,
    )


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
