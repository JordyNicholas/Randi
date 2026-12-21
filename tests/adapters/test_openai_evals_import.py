"""OpenAI Evals JSONL importer: event filtering, sample_id, zero-leak."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.adapters.import_support import (
    SECRET_DOCUMENT,
    SECRET_OUTPUT,
    SECRET_PROMPT,
    ArtifactCase,
    write_openai_evals,
)

from randi.adapters.openai_evals_import import OpenAIEvalsImportAdapter
from randi.domain.errors import ContractError
from randi.domain.models import PairedDataset

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "import"


def test_golden_openai_evals_skips_spec_and_final_report() -> None:
    rows = OpenAIEvalsImportAdapter(
        FIXTURES / "openai_evals_baseline.jsonl",
        variant="baseline",
        split="holdout",
        slice_field="lang",
    ).load()
    assert [row.case_id for row in rows] == ["invoice-1", "invoice-2"]
    assert rows[0].passed is False
    assert rows[1].passed is False
    assert rows[0].latency_ms == pytest.approx(12.5)
    assert rows[0].tokens_in == 11
    assert rows[0].slices == ("lang:en",)


def test_golden_pair_is_valid_paired_dataset() -> None:
    baseline = OpenAIEvalsImportAdapter(
        FIXTURES / "openai_evals_baseline.jsonl",
        variant="baseline",
        slice_field="lang",
    ).load()
    candidate = OpenAIEvalsImportAdapter(
        FIXTURES / "openai_evals_candidate.jsonl",
        variant="candidate",
        slice_field="lang",
    ).load()
    dataset = PairedDataset(results=(*baseline, *candidate))
    assert candidate[0].passed is True
    assert candidate[1].passed is True
    assert set(dataset.case_ids()) == {"invoice-1", "invoice-2"}


def test_missing_sample_id_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "missing.jsonl"
    path.write_text(
        json.dumps(
            {
                "type": "match",
                "data": {"correct": True, "expected": SECRET_DOCUMENT},
                "prompt": SECRET_PROMPT,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match=r"case_id|sample_id") as exc_info:
        OpenAIEvalsImportAdapter(path, variant="baseline").load()
    assert SECRET_PROMPT not in str(exc_info.value)
    assert SECRET_DOCUMENT not in str(exc_info.value)


def test_positional_sample_id_is_rejected(tmp_path: Path) -> None:
    path = write_openai_evals(
        tmp_path / "pos.jsonl",
        [ArtifactCase(case_id="test_case_0", passed=True, include_secrets=True)],
    )
    with pytest.raises(ContractError, match="positional") as exc_info:
        OpenAIEvalsImportAdapter(path, variant="baseline").load()
    assert SECRET_OUTPUT not in str(exc_info.value)


def test_duplicate_sample_id_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "dup.jsonl"
    path.write_text(
        json.dumps({"type": "match", "sample_id": "a", "data": {"correct": True}})
        + "\n"
        + json.dumps({"type": "match", "sample_id": "a", "data": {"correct": False}})
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="duplicate"):
        OpenAIEvalsImportAdapter(path, variant="baseline").load()


def test_match_and_metrics_merge_is_not_duplicate(tmp_path: Path) -> None:
    path = write_openai_evals(
        tmp_path / "ok.jsonl",
        [ArtifactCase(case_id="merged", passed=True)],
    )
    rows = OpenAIEvalsImportAdapter(path, variant="baseline").load()
    assert len(rows) == 1
    assert rows[0].case_id == "merged"
    assert rows[0].passed is True
    assert rows[0].cost_usd == pytest.approx(0.01)


def test_duplicate_metrics_events_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "dup-metrics.jsonl"
    path.write_text(
        json.dumps({"type": "metrics", "sample_id": "a", "data": {"accuracy": 0.9}})
        + "\n"
        + json.dumps({"type": "metrics", "sample_id": "a", "data": {"accuracy": 0.1}})
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="duplicate"):
        OpenAIEvalsImportAdapter(path, variant="baseline").load()


def test_conflicting_slices_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "conflict.jsonl"
    path.write_text(
        json.dumps(
            {
                "type": "match",
                "sample_id": "a",
                "lang": "en",
                "data": {"correct": True},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "metrics",
                "sample_id": "a",
                "lang": "de",
                "data": {"accuracy": 1.0},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="slices"):
        OpenAIEvalsImportAdapter(path, variant="baseline", slice_field="lang").load()


def test_matching_slices_across_events_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "same-slices.jsonl"
    path.write_text(
        json.dumps(
            {
                "type": "match",
                "sample_id": "a",
                "lang": "en",
                "data": {"correct": True},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "metrics",
                "sample_id": "a",
                "lang": "en",
                "data": {"accuracy": 1.0},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    rows = OpenAIEvalsImportAdapter(path, variant="baseline", slice_field="lang").load()
    assert rows[0].slices == ("en",)
    assert rows[0].passed is True


def test_secrets_are_stripped(tmp_path: Path) -> None:
    path = write_openai_evals(
        tmp_path / "secret.jsonl",
        [ArtifactCase(case_id="keep", passed=True, include_secrets=True)],
    )
    dumped = (
        OpenAIEvalsImportAdapter(path, variant="candidate").load()[0].model_dump_json()
    )
    assert SECRET_PROMPT not in dumped
    assert SECRET_DOCUMENT not in dumped
    assert SECRET_OUTPUT not in dumped
