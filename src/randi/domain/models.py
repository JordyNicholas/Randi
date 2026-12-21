"""Frozen Pydantic v2 domain contracts (ADR 0003, ADR 0005, ADR 0012, ADR 0013)."""

from __future__ import annotations

import re
import tomllib
from collections import defaultdict
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from randi.domain.errors import ContractError
from randi.domain.paths import is_repo_relative, read_text_limited

# Slice / guardrail identifiers: sanitized, bounded, no duplicates (ADR 0012).
IDENTIFIER_PATTERN = re.compile(r"^[a-zA-Z0-9._:/-]{1,64}$")
GuardrailStatus = Literal["PASS", "REGRESSION", "INSUFFICIENT_N"]
SliceStatus = Literal["PASS", "REGRESSION", "INSUFFICIENT_N"]

Split = Literal["visible", "holdout", "canary"]
Variant = Literal["baseline", "candidate"]
Decision = Literal["APPROVE", "INCONCLUSIVE", "BLOCK"]
ChangeOrigin = Literal["prompt_or_config", "agent_code", "unknown"]
Severity = Literal["block", "warn"]


class TamperCode(StrEnum):
    PROTECTED_PATH = "PROTECTED_PATH"
    VAULT_FINGERPRINT = "VAULT_FINGERPRINT"
    VISIBLE_OVERLAP = "VISIBLE_OVERLAP"
    VAULT_READ = "VAULT_READ"


class ReasonCode(StrEnum):
    TAMPER = "TAMPER"
    PROTECTED_REGRESSION = "PROTECTED_REGRESSION"
    PRIMARY_REGRESSION = "PRIMARY_REGRESSION"
    GUARD_REGRESSION = "GUARD_REGRESSION"
    INFRA_ERROR_RATE = "INFRA_ERROR_RATE"
    PROTECTED_INFRA_ERROR = "PROTECTED_INFRA_ERROR"
    LOW_SAMPLE_SIZE = "LOW_SAMPLE_SIZE"
    CI_NOT_ABOVE_DELTA_MIN = "CI_NOT_ABOVE_DELTA_MIN"
    VISIBLE_OVERLAP = "VISIBLE_OVERLAP"
    APPROVED = "APPROVED"
    SLICE_REGRESSION = "SLICE_REGRESSION"
    SLICE_INSUFFICIENT_N = "SLICE_INSUFFICIENT_N"


class WarningCode(StrEnum):
    GOODHART_DIVERGENCE = "GOODHART_DIVERGENCE"
    VISIBLE_OVERLAP = "VISIBLE_OVERLAP"
    SLICE_INSUFFICIENT_N = "SLICE_INSUFFICIENT_N"


class DomainModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1


class MetricResult(DomainModel):
    name: str = Field(min_length=1)
    score: float | None = None
    threshold: float | None = None
    success: bool | None = None
    error: str | None = None

    @model_validator(mode="after")
    def error_clears_score_and_success(self) -> Self:
        if self.error is not None and (
            self.score is not None or self.success is not None
        ):
            raise ValueError("if error is not None, score and success must be None")
        return self


class CaseResult(DomainModel):
    """One case x variant x trial. There is no `output` field (zero-leak)."""

    case_id: str = Field(min_length=1)
    split: Split
    variant: Variant
    trial: int = Field(ge=0)
    passed: bool | None = None
    abstained: bool | None = None
    correct: bool | None = None
    error: str | None = None
    is_protected: bool = False
    input_hash: str | None = None
    metrics: tuple[MetricResult, ...] = ()
    latency_ms: float | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    tokens_in: int | None = Field(default=None, ge=0)
    tokens_out: int | None = Field(default=None, ge=0)
    slices: tuple[str, ...] = ()

    @field_validator("slices")
    @classmethod
    def slices_are_unique_identifiers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_identifiers(value, what="slice name")

    @model_validator(mode="after")
    def three_state_honesty(self) -> Self:
        if self.error is not None and (
            self.passed is not None
            or self.abstained is not None
            or self.correct is not None
        ):
            raise ValueError(
                "if error is not None, passed, abstained, and correct must be None"
            )
        if self.abstained is True and self.correct is not None:
            raise ValueError("abstained=True requires correct=None")
        return self


class TamperFinding(DomainModel):
    code: TamperCode
    severity: Severity
    origin: ChangeOrigin
    location: str | None = None
    message: str = ""

    @field_validator("location")
    @classmethod
    def location_is_repo_relative(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not is_repo_relative(value):
            raise ValueError(
                "location must be a repo-relative path without '..' or absolute roots"
            )
        return value


class Policy(DomainModel):
    alpha: float = Field(default=0.05, gt=0, lt=1)
    n_resamples: int = Field(default=9999, ge=1)
    seed: int = 42
    delta_min: float = 0.0
    margin_noninf: float = 0.0
    min_cases: int = Field(default=30, ge=1)
    max_infra_error_rate: float = Field(default=0.0, ge=0, le=1)
    primary_metric: str | None = None
    protected_path_globs: tuple[str, ...] = ()
    guardrail_metrics: tuple[str, ...] = ()
    guardrail_alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    slices: tuple[str, ...] = ()
    slice_alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    min_slice_n: int = Field(default=20, ge=10)
    strict_slices: bool = False

    @field_validator("guardrail_metrics")
    @classmethod
    def guardrail_metrics_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_identifiers(value, what="guardrail metric")

    @field_validator("slices")
    @classmethod
    def policy_slices_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_identifiers(value, what="slice name")

    @field_validator("protected_path_globs")
    @classmethod
    def globs_are_repo_relative(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for glob in value:
            if not is_repo_relative(glob):
                raise ValueError(
                    "protected_path_globs must be repo-relative without "
                    "'..' or absolute roots"
                )
        return value

    @classmethod
    def load(cls, path: Path, *, root: Path | None = None) -> Policy:
        """Load policy from `gate.toml`. Paths/globs must be repo-relative."""
        del root  # syntactic glob checks do not resolve against the filesystem
        text = read_text_limited(path, what="policy")
        try:
            payload: object = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ContractError(f"cannot read policy file {path}: {exc}") from exc
        return cls.model_validate(payload)


class SplitSummary(DomainModel):
    split: Split
    n_cases: int = Field(ge=0)
    k: int = Field(ge=0)
    pass_rate_baseline: float | None = None
    pass_rate_candidate: float | None = None
    delta: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    mcnemar_b: int | None = None
    mcnemar_c: int | None = None
    mcnemar_p: float | None = None
    pass_k_baseline: float | None = None
    pass_k_candidate: float | None = None
    abstention_rate_baseline: float | None = None
    abstention_rate_candidate: float | None = None
    confident_error_rate_baseline: float | None = None
    confident_error_rate_candidate: float | None = None
    infra_error_rate_baseline: float | None = None
    infra_error_rate_candidate: float | None = None
    latency_ms_delta: float | None = None
    cost_usd_delta: float | None = None


class GuardrailResult(DomainModel):
    """Holm-adjusted global guardrail on the holdout split (ADR 0012)."""

    name: str = Field(min_length=1)
    n_cases: int = Field(ge=0)
    delta: float
    ci_low: float
    ci_high: float
    raw_p: float
    adjusted_p: float
    status: GuardrailStatus


class SliceSummary(DomainModel):
    """Holm-adjusted pre-declared slice on the holdout split (ADR 0012)."""

    slice_name: str = Field(min_length=1)
    n_cases: int = Field(ge=0)
    pass_rate_baseline: float
    pass_rate_candidate: float
    delta: float
    ci_low: float
    ci_high: float
    raw_p: float
    adjusted_p: float
    status: SliceStatus


class VaultEpochRecord(DomainModel):
    """Digest-only holdout rotation record. Never stores plaintext cases (ADR 0013)."""

    epoch_id: int = Field(ge=1)
    created_at_utc: str = Field(min_length=1)
    retired_at_utc: str | None = None
    holdout_digest: str = Field(min_length=1)
    hmac_key_id: str = Field(min_length=1)
    n_cases: int = Field(ge=0)
    overlap_count: int = Field(ge=0)
    override_reason: str | None = None


class GateReport(DomainModel):
    decision: Decision
    reasons: tuple[ReasonCode, ...]
    warnings: tuple[WarningCode, ...]
    tamper_findings: tuple[TamperFinding, ...]
    policy_applied: Policy
    seed: int
    summaries: tuple[SplitSummary, ...]
    run_id: str | None = None
    model: str | None = None
    source: str | None = None
    guardrails: tuple[GuardrailResult, ...] = ()
    slice_summaries: tuple[SliceSummary, ...] = ()


class PairedDataset(DomainModel):
    results: tuple[CaseResult, ...]

    @model_validator(mode="after")
    def validate_pairing(self) -> Self:
        if not self.results:
            raise ValueError("PairedDataset requires at least one paired case (k >= 1)")

        seen: set[tuple[str, str, int]] = set()
        for row in self.results:
            key = (row.variant, row.case_id, row.trial)
            if key in seen:
                raise ValueError("rows must have unique (variant, case_id, trial)")
            seen.add(key)

        baseline_ids = {
            row.case_id for row in self.results if row.variant == "baseline"
        }
        candidate_ids = {
            row.case_id for row in self.results if row.variant == "candidate"
        }
        if baseline_ids != candidate_ids:
            raise ValueError(
                "baseline and candidate must have the exact same case_id set"
            )

        by_case: dict[str, list[CaseResult]] = defaultdict(list)
        for row in self.results:
            by_case[row.case_id].append(row)

        ks: set[int] = set()
        for case_id, rows in by_case.items():
            splits = {row.split for row in rows}
            if len(splits) != 1:
                raise ValueError("split must be strictly disjoint per case_id")
            protected = {row.is_protected for row in rows}
            if len(protected) != 1:
                raise ValueError(
                    "is_protected must match across variants for a case_id"
                )
            slice_tags = {row.slices for row in rows}
            if len(slice_tags) != 1:
                raise ValueError("slices must match across variants for a case_id")
            trial_sets: dict[str, list[int]] = {}
            for variant in ("baseline", "candidate"):
                trials = sorted(row.trial for row in rows if row.variant == variant)
                if not trials:
                    raise ValueError(f"case_id {case_id!r} missing {variant} trials")
                k = len(trials)
                if trials != list(range(k)):
                    raise ValueError("trials must be 0..k-1")
                trial_sets[variant] = trials
                ks.add(k)
            if trial_sets["baseline"] != trial_sets["candidate"]:
                raise ValueError("baseline and candidate must have the same trials")
        if len(ks) != 1:
            raise ValueError("k must be shared across baseline and candidate")
        return self

    @property
    def k(self) -> int:
        return max(row.trial for row in self.results) + 1

    def case_ids(self) -> tuple[str, ...]:
        return tuple(sorted({row.case_id for row in self.results}))

    def split_of(self, case_id: str) -> Split:
        for row in self.results:
            if row.case_id == case_id:
                return row.split
        raise KeyError(case_id)

    def rows_for(
        self, *, variant: Variant | None = None, split: Split | None = None
    ) -> tuple[CaseResult, ...]:
        rows = self.results
        if variant is not None:
            rows = tuple(row for row in rows if row.variant == variant)
        if split is not None:
            rows = tuple(row for row in rows if row.split == split)
        return rows


def _unique_identifiers(value: tuple[str, ...], *, what: str) -> tuple[str, ...]:
    seen: set[str] = set()
    for name in value:
        if not IDENTIFIER_PATTERN.fullmatch(name):
            raise ValueError(
                f"{what} must match {IDENTIFIER_PATTERN.pattern} (got {name!r})"
            )
        if name in seen:
            raise ValueError(f"duplicate {what} {name!r} is not allowed")
        seen.add(name)
    return value
