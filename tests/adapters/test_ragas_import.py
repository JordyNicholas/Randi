"""Ragas JSON / JSONL / CSV importer: threshold, columns, zero-leak."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.adapters.import_support import (
    SECRET_DOCUMENT,
    SECRET_OUTPUT,
    SECRET_PROMPT,
    ArtifactCase,
    write_ragas_csv,
    write_ragas_json,
    write_ragas_jsonl,
)

from randi.adapters.ragas_import import RagasImportAdapter
from randi.domain.errors import ContractError
from randi.domain.models import PairedDataset

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "import"


def test_golden_ragas_json_maps_and_derives_pass() -> None:
    rows = RagasImportAdapter(
        FIXTURES / "ragas_baseline.json",
        variant="baseline",
        split="holdout",
        slice_field="lang",
        artifact_format="json",
        pass_threshold=0.5,
    ).load()
    assert [row.case_id for row in rows] == ["invoice-1", "invoice-2"]
    assert rows[0].passed is False
    assert rows[1].passed is False
    assert rows[0].slices == ("lang:en",)
    names = {metric.name for metric in rows[0].metrics}
    assert "faithfulness" in names
    assert "answer_relevancy" in names


def test_golden_ragas_csv_and_json_pair() -> None:
    baseline = RagasImportAdapter(
        FIXTURES / "ragas_baseline.csv",
        variant="baseline",
        slice_field="lang",
        artifact_format="csv",
    ).load()
    candidate = RagasImportAdapter(
        FIXTURES / "ragas_candidate.csv",
        variant="candidate",
        slice_field="lang",
        artifact_format="csv",
    ).load()
    dataset = PairedDataset(results=(*baseline, *candidate))
    assert candidate[0].passed is True
    json_cand = RagasImportAdapter(
        FIXTURES / "ragas_candidate.json",
        variant="candidate",
        slice_field="lang",
        artifact_format="json",
    ).load()
    assert json_cand[1].passed is True
    assert set(dataset.case_ids()) == {"invoice-1", "invoice-2"}


def test_pass_threshold_bounds_and_derivation(tmp_path: Path) -> None:
    path = write_ragas_json(
        tmp_path / "t.json",
        [ArtifactCase(case_id="m", passed=True, score=0.6)],
    )
    # Rewrite without explicit passed so threshold applies.
    payload = json.loads(path.read_text(encoding="utf-8"))
    del payload["scores"][0]["passed"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    row = RagasImportAdapter(path, variant="baseline", pass_threshold=0.5).load()[0]
    assert row.passed is True
    fail = RagasImportAdapter(path, variant="baseline", pass_threshold=0.7).load()[0]
    assert fail.passed is False
    with pytest.raises(ContractError, match="pass-threshold"):
        RagasImportAdapter(path, variant="baseline", pass_threshold=1.5).load()
    with pytest.raises(ContractError, match="pass-threshold"):
        RagasImportAdapter(path, variant="baseline", pass_threshold=float("nan")).load()


def test_missing_case_id_csv_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "missing.csv"
    path.write_text(
        "faithfulness,user_input\n0.9," + SECRET_PROMPT + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="case_id") as exc_info:
        RagasImportAdapter(path, variant="baseline", artifact_format="csv").load()
    assert SECRET_PROMPT not in str(exc_info.value)


def test_positional_and_duplicate_ids(tmp_path: Path) -> None:
    pos = write_ragas_json(
        tmp_path / "pos.json",
        [ArtifactCase(case_id="test_case_12", passed=True, include_secrets=True)],
    )
    with pytest.raises(ContractError, match="positional") as exc_info:
        RagasImportAdapter(pos, variant="baseline").load()
    assert SECRET_DOCUMENT not in str(exc_info.value)
    dup = write_ragas_csv(
        tmp_path / "dup.csv",
        [
            ArtifactCase(case_id="same", passed=True),
            ArtifactCase(case_id="same", passed=False),
        ],
    )
    with pytest.raises(ContractError, match="duplicate"):
        RagasImportAdapter(dup, variant="baseline", artifact_format="csv").load()


def test_csv_cell_cap_and_format_inference(tmp_path: Path) -> None:
    from randi.adapters.artifact_import import MAX_CSV_CELL_BYTES

    huge = tmp_path / "huge.csv"
    huge.write_text(
        "case_id,faithfulness\nok," + ("1" * (MAX_CSV_CELL_BYTES + 8)) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match=r"cell|field|size"):
        RagasImportAdapter(huge, variant="baseline", artifact_format="csv").load()
    inferred = write_ragas_csv(
        tmp_path / "ok.csv",
        [ArtifactCase(case_id="csv-1", passed=True)],
    )
    rows = RagasImportAdapter(inferred, variant="baseline").load()
    assert rows[0].case_id == "csv-1"


def test_jsonl_format_and_suffix_inference(tmp_path: Path) -> None:
    path = write_ragas_jsonl(
        tmp_path / "ok.jsonl",
        [ArtifactCase(case_id="jsonl-1", passed=True, score=0.9)],
    )
    explicit = RagasImportAdapter(
        path, variant="baseline", artifact_format="jsonl"
    ).load()
    inferred = RagasImportAdapter(path, variant="baseline").load()
    assert explicit[0].case_id == "jsonl-1"
    assert inferred[0].case_id == "jsonl-1"
    assert explicit[0].passed is True


def test_slice_field_is_excluded_from_metrics_and_passed(tmp_path: Path) -> None:
    path = tmp_path / "tier.json"
    path.write_text(
        json.dumps({"case_id": "keep", "faithfulness": 0.9, "tier": "0"}),
        encoding="utf-8",
    )
    ingested = RagasImportAdapter(path, variant="baseline").load()[0]
    assert "tier" in {metric.name for metric in ingested.metrics}
    assert ingested.passed is False
    row = RagasImportAdapter(path, variant="baseline", slice_field="tier").load()[0]
    names = {metric.name for metric in row.metrics}
    assert "tier" not in names
    assert "faithfulness" in names
    assert row.slices == ("0",)
    assert row.passed is True


def test_optional_int_preserves_integers_above_float53(tmp_path: Path) -> None:
    huge = 2**53 + 3
    path = tmp_path / "tokens.json"
    path.write_text(
        json.dumps(
            {
                "case_id": "keep",
                "passed": True,
                "faithfulness": 0.9,
                "tokens_in": str(huge),
            }
        ),
        encoding="utf-8",
    )
    row = RagasImportAdapter(path, variant="baseline").load()[0]
    assert row.tokens_in == huge
    floatish = tmp_path / "tokens-float.json"
    floatish.write_text(
        json.dumps(
            {
                "case_id": "keep",
                "passed": True,
                "faithfulness": 0.9,
                "tokens_out": "4.0",
            }
        ),
        encoding="utf-8",
    )
    assert RagasImportAdapter(floatish, variant="baseline").load()[0].tokens_out == 4


def test_secrets_are_stripped(tmp_path: Path) -> None:
    path = write_ragas_json(
        tmp_path / "secret.json",
        [ArtifactCase(case_id="keep", passed=True, include_secrets=True)],
    )
    dumped = RagasImportAdapter(path, variant="baseline").load()[0].model_dump_json()
    assert SECRET_PROMPT not in dumped
    assert SECRET_DOCUMENT not in dumped
    assert SECRET_OUTPUT not in dumped
