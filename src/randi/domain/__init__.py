"""Pure domain models and policies.

No I/O and no framework, ORM, or HTTP types. Statistical policy has no I/O
(ADR 0002, ADR 0003, ADR 0004, ADR 0005).
"""

from randi.domain.errors import ContractError, DomainError, QueryBudgetExceeded
from randi.domain.evaluator import evaluate
from randi.domain.fingerprints import VaultFingerprints
from randi.domain.models import (
    CaseResult,
    ChangeOrigin,
    Decision,
    GateReport,
    MetricResult,
    PairedDataset,
    Policy,
    ReasonCode,
    Split,
    SplitSummary,
    TamperCode,
    TamperFinding,
    Variant,
    WarningCode,
)
from randi.domain.scoring import ScoreOutcome
from randi.domain.sealed import SealedCase

__all__ = [
    "CaseResult",
    "ChangeOrigin",
    "ContractError",
    "Decision",
    "DomainError",
    "GateReport",
    "MetricResult",
    "PairedDataset",
    "Policy",
    "QueryBudgetExceeded",
    "ReasonCode",
    "ScoreOutcome",
    "SealedCase",
    "Split",
    "SplitSummary",
    "TamperCode",
    "TamperFinding",
    "Variant",
    "VaultFingerprints",
    "WarningCode",
    "evaluate",
]
