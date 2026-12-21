"""Promptfoo JSON artifact importer: mapping, pairing, zero-leak."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.adapters.import_support import (
    SECRET_DOCUMENT,
    SECRET_OUTPUT,
    SECRET_PROMPT,
    ArtifactCase,
    write_promptfoo,
)

from randi.adapters.promptfoo_import import PromptfooImportAdapter
from randi.domain.errors import ContractError
from randi.domain.models import PairedDataset

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "import"


def test_golden_promptfoo_maps_case_id_metrics_and_slices() -> None:
    rows = PromptfooImportAdapter(
        FIXTURES / "promptfoo_baseline.json",
        variant="baseline",
        split="holdout",
        slice_field="lang",
    ).load()
    assert [row.case_id for row in rows] == ["invoice-1", "invoice-2"]
    assert rows[0].passed is False
    assert rows[0].latency_ms == pytest.approx(12.5)
    assert rows[0].cost_usd == pytest.approx(0.01)
    assert rows[0].tokens_in == 11
    assert rows[0].tokens_out == 7
    assert rows[0].slices == ("lang:en",)
    assert rows[0].split == "holdout"
    assert rows[0].variant == "baseline"
    dumped = json.dumps([row.model_dump(mode="json") for row in rows])
    assert "raw" not in dumped or "input_hash" in dumped
    assert SECRET_PROMPT not in dumped


def test_golden_pair_is_valid_paired_dataset() -> None:
    baseline = PromptfooImportAdapter(
        FIXTURES / "promptfoo_baseline.json",
        variant="baseline",
        split="visible",
        slice_field="lang",
    ).load()
    candidate = PromptfooImportAdapter(
        FIXTURES / "promptfoo_candidate.json",
        variant="candidate",
        split="visible",
        slice_field="lang",
    ).load()
    dataset = PairedDataset(results=(*baseline, *candidate))
    assert dataset.k == 1
    assert set(dataset.case_ids()) == {"invoice-1", "invoice-2"}
    assert candidate[0].passed is True
    assert candidate[1].passed is True


def test_missing_case_id_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "missing.json"
    path.write_text(
        json.dumps(
            {
                "results": {
                    "results": [
                        {
                            "success": True,
                            "prompt": SECRET_PROMPT,
                            "testCase": {"vars": {"q": SECRET_DOCUMENT}},
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="case_id") as exc_info:
        PromptfooImportAdapter(path, variant="baseline").load()
    message = str(exc_info.value)
    assert SECRET_PROMPT not in message
    assert SECRET_DOCUMENT not in message


def test_positional_case_id_is_rejected(tmp_path: Path) -> None:
    path = write_promptfoo(
        tmp_path / "pos.json",
        [ArtifactCase(case_id="test_case_3", passed=True, include_secrets=True)],
    )
    with pytest.raises(ContractError, match="positional") as exc_info:
        PromptfooImportAdapter(path, variant="baseline").load()
    assert SECRET_PROMPT not in str(exc_info.value)
    assert SECRET_OUTPUT not in str(exc_info.value)


def test_duplicate_case_id_is_rejected(tmp_path: Path) -> None:
    path = write_promptfoo(
        tmp_path / "dup.json",
        [
            ArtifactCase(case_id="same", passed=True),
            ArtifactCase(case_id="same", passed=False),
        ],
    )
    with pytest.raises(ContractError, match="duplicate"):
        PromptfooImportAdapter(path, variant="baseline").load()


def test_outputs_list_and_top_level_id(tmp_path: Path) -> None:
    path = tmp_path / "outputs.json"
    path.write_text(
        json.dumps(
            {
                "outputs": [
                    {
                        "id": "top-id",
                        "success": True,
                        "latencyMs": 1,
                        "cost": 0.0,
                        "response": {"tokenUsage": {"prompt": 2, "completion": 3}},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    rows = PromptfooImportAdapter(path, variant="candidate").load()
    assert rows[0].case_id == "top-id"
    assert rows[0].tokens_in == 2
    assert rows[0].tokens_out == 3


def test_secrets_are_stripped_from_case_result(tmp_path: Path) -> None:
    path = write_promptfoo(
        tmp_path / "secret.json",
        [ArtifactCase(case_id="keep", passed=True, include_secrets=True)],
    )
    row = PromptfooImportAdapter(path, variant="baseline").load()[0]
    dumped = row.model_dump_json()
    assert SECRET_PROMPT not in dumped
    assert SECRET_DOCUMENT not in dumped
    assert SECRET_OUTPUT not in dumped
    assert row.case_id == "keep"
