"""Hexagonal ports (`typing.Protocol`). BudgetLedger is M5 (ADR 0002, ADR 0009)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from randi.domain.adaptive import BudgetSnapshot, ReleaseDecision
from randi.domain.models import CaseResult, GateReport, TamperFinding
from randi.domain.scoring import ScoreOutcome
from randi.domain.sealed import SealedCase


class EvalResultSource(Protocol):
    """Read already-produced per-case results (JSONL or vendor artifacts)."""

    def load(self) -> tuple[CaseResult, ...]: ...


class ChangeInspector(Protocol):
    """Origin-aware diff + copy checks. Must not receive plaintext holdout."""

    def inspect(self) -> tuple[TamperFinding, ...]: ...


class Reporter(Protocol):
    """Render a GateReport as aggregates only (zero-leak)."""

    def render(self, report: GateReport) -> str: ...


@dataclass(frozen=True, slots=True)
class InvocationOutcome:
    """Ephemeral subprocess outcome. stdout/stderr must not be persisted."""

    returncode: int | None
    timed_out: bool
    truncated: bool
    stdout: bytes
    stderr: bytes
    latency_ms: float
    cost_usd: float | None = None


class AppRunner(Protocol):
    """Run baseline or candidate on one case payload, isolated from secrets."""

    def invoke(self, argv: Sequence[str], stdin: bytes) -> InvocationOutcome: ...

    def runner_digest(self, argv: Sequence[str]) -> str: ...


class Scorer(Protocol):
    """Score ephemeral output against expected data. Must not return raw output."""

    def score(self, output: bytes, expected: object) -> ScoreOutcome: ...

    def scorer_digest(self) -> str: ...


class HoldoutVault(Protocol):
    """Sealed cases plus a monotonic, fail-closed query counter."""

    def load_cases(self) -> tuple[SealedCase, ...]: ...

    def case_digest(self, case: SealedCase) -> str: ...

    def verify_digest(self, case: SealedCase, digest: str) -> bool: ...

    def query_count(self) -> int: ...

    def consume_query(self) -> int: ...


class GitHubReporter(Protocol):
    """Publish aggregates-only reports to GitHub (Action). Zero holdout text."""

    def render(self, report: GateReport) -> str: ...

    def publish(self, report: GateReport) -> None: ...


class BudgetLedger(Protocol):
    """Atomic, monotonic adaptive-holdout budget. Fail-closed on corruption."""

    def snapshot(self) -> BudgetSnapshot: ...

    def transact(
        self,
        decide: Callable[[BudgetSnapshot], ReleaseDecision],
    ) -> ReleaseDecision: ...


class ResultCache(Protocol):
    """Per-trial cache keyed by immutable SHA-256 digests. Stores CaseResult only."""

    def get(
        self,
        *,
        case_digest: str,
        runner_digest: str,
        scorer_digest: str,
        trial_index: int,
        schema_version: int,
    ) -> CaseResult | None: ...

    def put(
        self,
        *,
        case_digest: str,
        runner_digest: str,
        scorer_digest: str,
        trial_index: int,
        schema_version: int,
        result: CaseResult,
    ) -> None: ...


__all__ = [
    "AppRunner",
    "BudgetLedger",
    "ChangeInspector",
    "EvalResultSource",
    "GitHubReporter",
    "HoldoutVault",
    "InvocationOutcome",
    "Reporter",
    "ResultCache",
    "Scorer",
]
