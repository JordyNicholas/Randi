"""Deterministic (k, min_hits) sweep over the synthetic shingle corpus."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from examples.shingle_calibration.corpus import (
    CALIBRATION_HMAC_KEY,
    CorpusDocument,
    candidate_documents,
    holdout_records,
    leak_needles,
)
from randi.domain.fingerprints import (
    DEFAULT_MIN_HITS,
    DEFAULT_SHINGLE_SIZE,
    VaultFingerprints,
    build_vault_fingerprints,
    digest_in_set,
    iter_shingles,
    leak_substrings_in_output,
    unique_shingle_digests,
)
from randi.domain.stats import WilsonInterval, wilson_score_interval

SHINGLE_SIZES: tuple[int, ...] = (3, 4, 5, 6, 7, 8)
MIN_HITS_VALUES: tuple[int, ...] = (1, 2, 3)
PRODUCTION_DEFAULT: tuple[int, int] = (DEFAULT_SHINGLE_SIZE, DEFAULT_MIN_HITS)

_HMAC_HEX = re.compile(r"\b[0-9a-f]{64}\b")
Decision = Literal["block", "clear"]


@dataclass(frozen=True)
class Confusion:
    tp: int
    fp: int
    tn: int
    fn: int
    fp_by_category: Mapping[str, int]
    fn_by_category: Mapping[str, int]

    @property
    def n_negative(self) -> int:
        return self.fp + self.tn

    @property
    def n_positive(self) -> int:
        return self.tp + self.fn

    @property
    def fpr(self) -> float:
        return 0.0 if self.n_negative == 0 else self.fp / self.n_negative

    @property
    def tpr(self) -> float:
        return 0.0 if self.n_positive == 0 else self.tp / self.n_positive


@dataclass(frozen=True)
class SweepCell:
    shingle_size: int
    min_hits: int
    confusion: Confusion
    fpr_ci: WilsonInterval
    tpr_ci: WilsonInterval
    is_production_default: bool

    def as_public_dict(self) -> dict[str, object]:
        return {
            "shingle_size": self.shingle_size,
            "min_hits": self.min_hits,
            "tp": self.confusion.tp,
            "fp": self.confusion.fp,
            "tn": self.confusion.tn,
            "fn": self.confusion.fn,
            "fpr": self.confusion.fpr,
            "tpr": self.confusion.tpr,
            "fpr_ci95": [self.fpr_ci.low, self.fpr_ci.high],
            "tpr_ci95": [self.tpr_ci.low, self.tpr_ci.high],
            "fp_by_category": dict(self.confusion.fp_by_category),
            "fn_by_category": dict(self.confusion.fn_by_category),
            "is_production_default": self.is_production_default,
        }


@dataclass(frozen=True)
class CalibrationReport:
    cells: tuple[SweepCell, ...]
    n_holdout: int
    n_negative: int
    n_positive: int
    hmac_key_bytes: int
    chosen_shingle_size: int
    chosen_min_hits: int
    limitations: tuple[str, ...]

    def as_public_dict(self) -> dict[str, object]:
        return {
            "n_holdout": self.n_holdout,
            "n_negative": self.n_negative,
            "n_positive": self.n_positive,
            "hmac_key_bytes": self.hmac_key_bytes,
            "chosen_shingle_size": self.chosen_shingle_size,
            "chosen_min_hits": self.chosen_min_hits,
            "cells": [cell.as_public_dict() for cell in self.cells],
            "limitations": list(self.limitations),
        }

    def public_json(self) -> str:
        return json.dumps(self.as_public_dict(), indent=2, sort_keys=True) + "\n"

    def markdown_table(self) -> str:
        header = (
            "| k | min_hits | TP | FP | TN | FN | FPR | FPR 95% Wilson | "
            "TPR | TPR 95% Wilson | default |\n"
            "|---:|---:|---:|---:|---:|---:|---:|---|---:|---|---|"
        )
        rows = [header]
        for cell in self.cells:
            mark = "yes" if cell.is_production_default else ""
            conf = cell.confusion
            fpr_ci = cell.fpr_ci
            tpr_ci = cell.tpr_ci
            rows.append(
                f"| {cell.shingle_size} | {cell.min_hits} | {conf.tp} | "
                f"{conf.fp} | {conf.tn} | {conf.fn} | {conf.fpr:.4f} | "
                f"[{fpr_ci.low:.4f}, {fpr_ci.high:.4f}] | {conf.tpr:.4f} | "
                f"[{tpr_ci.low:.4f}, {tpr_ci.high:.4f}] | {mark} |"
            )
        return "\n".join(rows) + "\n"


LIMITATIONS: tuple[str, ...] = (
    "This calibration uses a labeled synthetic corpus, not a real production vault.",
    "Do not treat the measured FPR/TPR as a universal guarantee.",
    "Teams whose prompts share long boilerplate headers with vault text should "
    "re-run this sweep on their own templates before enabling BLOCK.",
    "Reports omit holdout plaintext and HMAC digests by construction.",
)


def run_calibration(
    *,
    shingle_sizes: Sequence[int] = SHINGLE_SIZES,
    min_hits_values: Sequence[int] = MIN_HITS_VALUES,
    key: bytes = CALIBRATION_HMAC_KEY,
) -> CalibrationReport:
    holdout = holdout_records()
    candidates = candidate_documents()
    cells: list[SweepCell] = []
    for shingle_size in shingle_sizes:
        fingerprints = build_vault_fingerprints(
            holdout, key, shingle_size=shingle_size, min_hits=1
        )
        cached = tuple(
            (
                doc,
                unique_shingle_digests(key, iter_shingles(doc.text, shingle_size)),
            )
            for doc in candidates
        )
        for min_hits in min_hits_values:
            configured = fingerprints.model_copy(update={"min_hits": min_hits})
            confusion = _evaluate_cached(configured, cached)
            cells.append(
                SweepCell(
                    shingle_size=shingle_size,
                    min_hits=min_hits,
                    confusion=confusion,
                    fpr_ci=wilson_score_interval(confusion.fp, confusion.n_negative),
                    tpr_ci=wilson_score_interval(confusion.tp, confusion.n_positive),
                    is_production_default=(
                        (shingle_size, min_hits) == PRODUCTION_DEFAULT
                    ),
                )
            )
    report = CalibrationReport(
        cells=tuple(cells),
        n_holdout=len(holdout),
        n_negative=sum(1 for doc in candidates if doc.role == "negative"),
        n_positive=sum(1 for doc in candidates if doc.role == "positive"),
        hmac_key_bytes=len(key),
        chosen_shingle_size=DEFAULT_SHINGLE_SIZE,
        chosen_min_hits=DEFAULT_MIN_HITS,
        limitations=LIMITATIONS,
    )
    _assert_zero_leak(report)
    return report


def cell_for(
    report: CalibrationReport, *, shingle_size: int, min_hits: int
) -> SweepCell:
    for cell in report.cells:
        if cell.shingle_size == shingle_size and cell.min_hits == min_hits:
            return cell
    raise KeyError("calibration cell is missing")


def production_cell(report: CalibrationReport) -> SweepCell:
    return cell_for(
        report,
        shingle_size=report.chosen_shingle_size,
        min_hits=report.chosen_min_hits,
    )


def _evaluate_cached(
    fingerprints: VaultFingerprints,
    cached: Sequence[tuple[CorpusDocument, tuple[str, ...]]],
) -> Confusion:
    tp = fp = tn = fn = 0
    fp_by: Counter[str] = Counter()
    fn_by: Counter[str] = Counter()
    known = fingerprints.digest_set("holdout")
    min_hits = fingerprints.min_hits
    for doc, digests in cached:
        hits = 0
        for digest in digests:
            if digest_in_set(digest, known):
                hits += 1
                if hits >= min_hits:
                    break
        predicted: Decision = "block" if hits >= min_hits else "clear"
        actual: Decision = "block" if doc.role == "positive" else "clear"
        if predicted == "block" and actual == "block":
            tp += 1
        elif predicted == "block" and actual == "clear":
            fp += 1
            fp_by[doc.category] += 1
        elif predicted == "clear" and actual == "clear":
            tn += 1
        else:
            fn += 1
            fn_by[doc.category] += 1
    return Confusion(
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        fp_by_category=dict(sorted(fp_by.items())),
        fn_by_category=dict(sorted(fn_by.items())),
    )


def _assert_zero_leak(report: CalibrationReport) -> None:
    blob = report.public_json() + report.markdown_table() + " ".join(report.limitations)
    if leak_substrings_in_output(leak_needles(), blob):
        raise RuntimeError("calibration report leaked holdout plaintext")
    if _HMAC_HEX.search(blob):
        raise RuntimeError("calibration report leaked HMAC digest")
    payload = report.as_public_dict()
    _forbid_raw_fields(payload)


def _forbid_raw_fields(payload: object) -> None:
    if isinstance(payload, dict):
        mapping = cast(dict[object, object], payload)
        forbidden = {"text", "case_id", "input", "output", "actual_output", "digest"}
        keys = {str(key).lower() for key in mapping}
        if keys & forbidden:
            raise RuntimeError("calibration report contained forbidden fields")
        for value in mapping.values():
            _forbid_raw_fields(value)
    elif isinstance(payload, list):
        for item in cast(list[object], payload):
            _forbid_raw_fields(item)
