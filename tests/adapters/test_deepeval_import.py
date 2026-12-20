"""DeepEvalImportAdapter: explicit case_id, mapping, zero-leak stripping."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from randi.adapters.deepeval_import import DeepEvalImportAdapter
from randi.domain.errors import ContractError

SECRET_INPUT = "SEALED_HOLDOUT_INPUT_TEXT"
SECRET_OUTPUT = "SEALED_HOLDOUT_ACTUAL_OUTPUT"
SECRET_EXPECTED = "SEALED_GOLD_EXPECTED_OUTPUT"
SECRET_CONTEXT = "SEALED_RETRIEVAL_CONTEXT"


def _case(
    *,
    case_id: str | None = "invoice-1",
    name: str = "invoice-1",
    extra_meta: dict[str, object] | None = None,
    include_leaky: bool = True,
    split: str = "visible",
    success: bool = True,
    variant: str | None = None,
) -> dict[str, object]:
    meta: dict[str, object] = {"split": split, "trial": 0, "is_protected": False}
    if extra_meta:
        meta.update(extra_meta)
    if case_id is not None:
        meta["case_id"] = case_id
    payload: dict[str, object] = {
        "name": name,
        "success": success,
        "conversational": False,
        "metricsData": [
            {
                "name": "Groundedness",
                "score": 0.9,
                "threshold": 0.7,
                "success": success,
                "error": None,
            }
        ],
        "additionalMetadata": meta,
        "tokenCost": 0.01,
        "completionTime": 0.25,
    }
    if variant is not None:
        payload["variant"] = variant
    if include_leaky:
        payload["input"] = SECRET_INPUT
        payload["actualOutput"] = SECRET_OUTPUT
        payload["expectedOutput"] = SECRET_EXPECTED
        payload["retrievalContext"] = [SECRET_CONTEXT]
        payload["context"] = [SECRET_CONTEXT]
    return payload


def test_valid_import_maps_explicit_case_id_and_metrics(tmp_path: Path) -> None:
    path = tmp_path / "run.json"
    path.write_text(
        json.dumps({"testResults": [_case(variant="baseline")]}),
        encoding="utf-8",
    )
    rows = DeepEvalImportAdapter(path, variant="baseline").load()
    assert len(rows) == 1
    row = rows[0]
    assert row.case_id == "invoice-1"
    assert row.split == "visible"
    assert row.variant == "baseline"
    assert row.passed is True
    assert row.metrics[0].name == "Groundedness"
    assert row.cost_usd == 0.01
    assert row.latency_ms == pytest.approx(250.0)
    dumped = json.dumps(row.model_dump(mode="json"))
    assert SECRET_INPUT not in dumped
    assert SECRET_OUTPUT not in dumped
    assert SECRET_EXPECTED not in dumped
    assert SECRET_CONTEXT not in dumped
    assert "actualOutput" not in dumped
    assert "input" not in dumped or "input_hash" in dumped


def test_top_level_case_id_is_accepted(tmp_path: Path) -> None:
    payload = _case(case_id=None, include_leaky=False)
    payload["case_id"] = "explicit-top"
    payload["variant"] = "candidate"
    path = tmp_path / "one.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    rows = DeepEvalImportAdapter(path, variant="candidate").load()
    assert rows[0].case_id == "explicit-top"


def test_missing_case_id_is_contract_error(tmp_path: Path) -> None:
    payload = _case(case_id=None, name="invoice-stable", include_leaky=True)
    path = tmp_path / "missing.json"
    path.write_text(json.dumps({"test_results": [payload]}), encoding="utf-8")
    with pytest.raises(ContractError, match="explicit case_id"):
        DeepEvalImportAdapter(path, variant="baseline").load()


def test_positional_test_case_n_is_rejected(tmp_path: Path) -> None:
    payload = _case(case_id="test_case_0", name="test_case_0", include_leaky=True)
    path = tmp_path / "pos.json"
    path.write_text(json.dumps([payload]), encoding="utf-8")
    with pytest.raises(ContractError, match="positional"):
        DeepEvalImportAdapter(path, variant="baseline").load()


def test_blank_case_id_is_rejected(tmp_path: Path) -> None:
    payload = _case(case_id="   ", include_leaky=False)
    path = tmp_path / "blank.json"
    path.write_text(json.dumps({"testCases": [payload]}), encoding="utf-8")
    with pytest.raises(ContractError, match="explicit case_id"):
        DeepEvalImportAdapter(path, variant="baseline").load()


def test_unknown_split_rejected_and_three_state_honored(tmp_path: Path) -> None:
    payload = _case(
        extra_meta={"split": "train", "abstained": True, "correct": None},
        include_leaky=False,
    )
    path = tmp_path / "split.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ContractError, match="split"):
        DeepEvalImportAdapter(path, variant="baseline").load()
    good = _case(
        extra_meta={"abstained": True, "correct": None, "passed": False},
        success=False,
        include_leaky=False,
        split="holdout",
    )
    path.write_text(json.dumps(good), encoding="utf-8")
    row = DeepEvalImportAdapter(path, variant="candidate").load()[0]
    assert row.abstained is True
    assert row.correct is None
    assert row.split == "holdout"
    assert row.passed is False


def test_errors_do_not_echo_leaky_payload(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not-json " + SECRET_OUTPUT, encoding="utf-8")
    with pytest.raises(ContractError, match="malformed") as exc_info:
        DeepEvalImportAdapter(path, variant="baseline").load()
    assert SECRET_OUTPUT not in str(exc_info.value)


def test_jsonl_import(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text(
        json.dumps(_case(case_id="a", variant="baseline"))
        + "\n"
        + json.dumps(_case(case_id="b", variant="baseline"))
        + "\n",
        encoding="utf-8",
    )
    rows = DeepEvalImportAdapter(path, variant="baseline").load()
    assert [row.case_id for row in rows] == ["a", "b"]


def test_empty_and_non_object_payloads_fail_closed(tmp_path: Path) -> None:
    empty = tmp_path / "empty.json"
    empty.write_text("   \n", encoding="utf-8")
    with pytest.raises(ContractError, match="empty"):
        DeepEvalImportAdapter(empty, variant="baseline").load()
    scalar = tmp_path / "scalar.json"
    scalar.write_text("1\n", encoding="utf-8")
    with pytest.raises(ContractError, match="object, array, or JSONL"):
        DeepEvalImportAdapter(scalar, variant="baseline").load()
    none = tmp_path / "none.json"
    none.write_text("[]\n", encoding="utf-8")
    with pytest.raises(ContractError, match="no test cases"):
        DeepEvalImportAdapter(none, variant="baseline").load()


def test_jsonl_malformed_line_is_content_free(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text("{not-json " + SECRET_OUTPUT + "\n", encoding="utf-8")
    with pytest.raises(ContractError, match="malformed JSON") as exc_info:
        DeepEvalImportAdapter(path, variant="baseline").load()
    assert SECRET_OUTPUT not in str(exc_info.value)
    assert "line 1" in str(exc_info.value)


def test_jsonl_recursion_error_is_content_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text("{}\n", encoding="utf-8")

    def boom(_text: str) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("randi.adapters.deepeval_import.json.loads", boom)
    with pytest.raises(ContractError, match="malformed JSON") as exc_info:
        DeepEvalImportAdapter(path, variant="baseline").load()
    assert "too deep" not in str(exc_info.value)
    assert "RecursionError" not in str(exc_info.value)


def test_variant_mismatch_and_required_variant(tmp_path: Path) -> None:
    payload = _case(variant="baseline", include_leaky=False)
    path = tmp_path / "var.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ContractError, match="variant"):
        DeepEvalImportAdapter(path, variant="candidate").load()
    missing = _case(include_leaky=False)
    path.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ContractError, match="variant is required"):
        DeepEvalImportAdapter(path).load()


def test_trial_and_boolean_fields_and_canary_split(tmp_path: Path) -> None:
    path = tmp_path / "trial.json"
    path.write_text(
        json.dumps(
            _case(extra_meta={"split": "canary", "trial": -1}, include_leaky=False)
        ),
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="trial"):
        DeepEvalImportAdapter(path, variant="baseline").load()
    path.write_text(
        json.dumps(
            _case(
                extra_meta={"split": "canary", "trial": 2, "is_protected": "yes"},
                include_leaky=False,
            )
        ),
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="boolean"):
        DeepEvalImportAdapter(path, variant="baseline").load()
    good = _case(
        extra_meta={"split": "canary", "trial": 2, "is_protected": True},
        include_leaky=False,
    )
    good["tokens_in"] = 3
    good["tokens_out"] = 7
    good["cost_usd"] = -1
    path.write_text(json.dumps(good), encoding="utf-8")
    row = DeepEvalImportAdapter(path, variant="baseline").load()[0]
    assert row.split == "canary"
    assert row.trial == 2
    assert row.is_protected is True
    assert row.tokens_in == 3
    assert row.tokens_out == 7
    assert row.cost_usd is None


def test_test_cases_key_and_non_object_row(tmp_path: Path) -> None:
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps({"test_cases": [_case(include_leaky=False, variant="baseline")]}),
        encoding="utf-8",
    )
    rows = DeepEvalImportAdapter(path, variant="baseline").load()
    assert rows[0].case_id == "invoice-1"
    path.write_text(json.dumps([1]), encoding="utf-8")
    with pytest.raises(ContractError, match="must be an object"):
        DeepEvalImportAdapter(path, variant="baseline").load()


def test_metric_error_clears_score(tmp_path: Path) -> None:
    payload = _case(include_leaky=False, success=False)
    payload["metricsData"] = [
        {"name": "Groundedness", "score": None, "success": None, "error": "timeout"}
    ]
    payload["success"] = False
    path = tmp_path / "err.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    row = DeepEvalImportAdapter(path, variant="baseline").load()[0]
    assert row.passed is None
    assert row.metrics[0].error == "timeout"
    assert row.metrics[0].score is None
