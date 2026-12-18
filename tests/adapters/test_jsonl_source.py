"""JsonlSource adapter tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.helpers import case_result

from randi.adapters.jsonl import JsonlSource
from randi.domain.errors import ContractError


def test_load_valid_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "baseline.jsonl"
    row = case_result(case_id="alpha", variant="baseline")
    path.write_text(row.model_dump_json() + "\n", encoding="utf-8")
    loaded = JsonlSource(path, variant="baseline").load()
    assert len(loaded) == 1
    assert loaded[0].case_id == "alpha"
    assert loaded[0].variant == "baseline"


def test_fills_variant_when_omitted(tmp_path: Path) -> None:
    path = tmp_path / "cand.jsonl"
    payload = case_result(case_id="alpha").model_dump(mode="json")
    del payload["variant"]
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    loaded = JsonlSource(path, variant="candidate").load()
    assert loaded[0].variant == "candidate"


def test_rejects_variant_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "cand.jsonl"
    row = case_result(case_id="alpha", variant="baseline")
    path.write_text(row.model_dump_json() + "\n", encoding="utf-8")
    with pytest.raises(ContractError, match="variant"):
        JsonlSource(path, variant="candidate").load()


def test_rejects_invalid_json_and_schema(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text("{not-json\n", encoding="utf-8")
    with pytest.raises(ContractError):
        JsonlSource(path, variant="baseline").load()
    path.write_text(
        json.dumps({"case_id": "a", "split": "holdout", "output": "nope"}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError):
        JsonlSource(path, variant="baseline").load()


def test_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    row = case_result(case_id="alpha", variant="candidate")
    path.write_text("\n" + row.model_dump_json() + "\n\n", encoding="utf-8")
    loaded = JsonlSource(path, variant="candidate").load()
    assert len(loaded) == 1
