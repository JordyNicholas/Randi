"""PairedDataset invariants (ADR 0003)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from tests.helpers import case_result, paired_cases

from randi.domain.models import PairedDataset


def test_accepts_unique_pairs_with_matching_k() -> None:
    rows = paired_cases(2, k=2, prefix="x")
    dataset = PairedDataset(results=tuple(rows))
    assert dataset.k == 2
    assert dataset.case_ids() == ("x-0", "x-1")


def test_rejects_duplicate_variant_case_trial() -> None:
    row = case_result(case_id="a", trial=0, variant="baseline")
    dup = case_result(case_id="a", trial=0, variant="baseline", passed=False)
    other = case_result(case_id="a", trial=0, variant="candidate")
    with pytest.raises(ValidationError, match="unique"):
        PairedDataset(results=(row, dup, other))


def test_rejects_missing_candidate_or_baseline() -> None:
    only_baseline = case_result(case_id="a", variant="baseline")
    with pytest.raises(ValidationError):
        PairedDataset(results=(only_baseline,))


def test_rejects_unequal_trial_counts() -> None:
    rows = [
        case_result(case_id="a", variant="baseline", trial=0),
        case_result(case_id="a", variant="candidate", trial=0),
        case_result(case_id="a", variant="baseline", trial=1),
    ]
    with pytest.raises(ValidationError, match="trial"):
        PairedDataset(results=tuple(rows))


def test_rejects_non_contiguous_trials() -> None:
    rows = [
        case_result(case_id="a", variant="baseline", trial=0),
        case_result(case_id="a", variant="candidate", trial=0),
        case_result(case_id="a", variant="baseline", trial=2),
        case_result(case_id="a", variant="candidate", trial=2),
    ]
    with pytest.raises(ValidationError, match=r"0\.\.k-1"):
        PairedDataset(results=tuple(rows))


def test_rejects_split_mismatch_for_same_case_id() -> None:
    rows = [
        case_result(case_id="a", variant="baseline", split="holdout"),
        case_result(case_id="a", variant="candidate", split="visible"),
    ]
    with pytest.raises(ValidationError, match="split"):
        PairedDataset(results=tuple(rows))


def test_rejects_case_id_in_two_splits() -> None:
    rows = [
        case_result(case_id="a", variant="baseline", split="holdout"),
        case_result(case_id="a", variant="candidate", split="holdout"),
        case_result(case_id="a", variant="baseline", split="canary", trial=0),
        case_result(case_id="a", variant="candidate", split="canary", trial=0),
    ]
    with pytest.raises(ValidationError):
        PairedDataset(results=tuple(rows))


def test_rejects_slice_mismatch() -> None:
    rows = [
        case_result(case_id="a", variant="baseline", slices=("lang:en",)),
        case_result(case_id="a", variant="candidate", slices=("lang:de",)),
    ]
    with pytest.raises(ValidationError, match="slices"):
        PairedDataset(results=tuple(rows))


def test_accepts_matching_slices() -> None:
    rows = [
        case_result(case_id="a", variant="baseline", slices=("lang:en",)),
        case_result(case_id="a", variant="candidate", slices=("lang:en",)),
    ]
    dataset = PairedDataset(results=tuple(rows))
    assert dataset.results[0].slices == ("lang:en",)


def test_rejects_is_protected_mismatch() -> None:
    rows = [
        case_result(case_id="a", variant="baseline", is_protected=True),
        case_result(case_id="a", variant="candidate", is_protected=False),
    ]
    with pytest.raises(ValidationError, match="is_protected"):
        PairedDataset(results=tuple(rows))


def test_rejects_unequal_case_id_sets() -> None:
    rows = [
        case_result(case_id="a", variant="baseline"),
        case_result(case_id="a", variant="candidate"),
        case_result(case_id="b", variant="baseline"),
        case_result(case_id="b", variant="candidate"),
        case_result(case_id="c", variant="baseline"),
        case_result(case_id="d", variant="candidate"),
    ]
    with pytest.raises(ValidationError, match="case_id"):
        PairedDataset(results=tuple(rows))


def test_requires_k_at_least_one() -> None:
    with pytest.raises(ValidationError):
        PairedDataset(results=())


def test_disjoint_splits_across_different_case_ids() -> None:
    rows = [
        *paired_cases(1, split="visible", prefix="v"),
        *paired_cases(1, split="holdout", prefix="h"),
        *paired_cases(1, split="canary", prefix="c"),
    ]
    dataset = PairedDataset(results=tuple(rows))
    assert dataset.split_of("v-0") == "visible"
    assert dataset.split_of("h-0") == "holdout"
    assert dataset.split_of("c-0") == "canary"
