"""Holm-Bonferroni step-down (Holm 1979). Runtime: stdlib only (ADR 0012)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import NamedTuple


class HolmItem(NamedTuple):
    id: str
    raw_p: float
    adjusted_p: float
    rejected: bool


def holm_bonferroni(
    tests: Sequence[tuple[str, float]],
    *,
    alpha: float = 0.05,
) -> tuple[HolmItem, ...]:
    """Monotone Holm-Bonferroni adjusted p-values in the original order.

    Sort raw p-values ascending. Then

        p_adj,(k) = min(1, max(p_adj,(k-1), (m - k + 1) * p_(k)))

    Reject iff ``adjusted_p <= alpha`` (equivalently the step-down rule
    ``p_(k) <= alpha / (m - k + 1)``). ``m == 0`` returns an empty tuple.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    checked: list[tuple[str, float]] = []
    for identity, raw_p in tests:
        if not math.isfinite(raw_p) or raw_p < 0.0 or raw_p > 1.0:
            raise ValueError("raw_p must be a finite number in [0, 1]")
        checked.append((identity, float(raw_p)))
    m = len(checked)
    if m == 0:
        return ()

    order = sorted(range(m), key=lambda index: (checked[index][1], index))
    adjusted = [0.0] * m
    running = 0.0
    for rank, index in enumerate(order, start=1):
        raw = checked[index][1]
        candidate = (m - rank + 1) * raw
        running = min(1.0, max(running, candidate))
        adjusted[index] = running

    return tuple(
        HolmItem(
            id=identity,
            raw_p=raw_p,
            adjusted_p=adjusted[index],
            rejected=adjusted[index] <= alpha,
        )
        for index, (identity, raw_p) in enumerate(checked)
    )
