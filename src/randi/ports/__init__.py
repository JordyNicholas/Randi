"""v0.1 ports (`typing.Protocol`). v0.2 ports are not stubbed (ADR 0002)."""

from __future__ import annotations

from typing import Protocol

from randi.domain.models import CaseResult, GateReport, TamperFinding


class EvalResultSource(Protocol):
    """Read already-produced per-case results (JSONL, later DeepEval import)."""

    def load(self) -> tuple[CaseResult, ...]: ...


class ChangeInspector(Protocol):
    """Origin-aware diff + copy checks. Must not receive plaintext holdout."""

    def inspect(self) -> tuple[TamperFinding, ...]: ...


class Reporter(Protocol):
    """Render a GateReport as aggregates only (zero-leak)."""

    def render(self, report: GateReport) -> str: ...


__all__ = ["ChangeInspector", "EvalResultSource", "Reporter"]
