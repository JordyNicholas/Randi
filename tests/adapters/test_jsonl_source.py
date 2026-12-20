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


def test_non_object_jsonl_error_is_content_free(tmp_path: Path) -> None:
    sentinel = "SEALED_HOLDOUT_JSONL_SENTINEL_9afa"
    path = tmp_path / f"{sentinel}.jsonl"
    path.write_text(json.dumps([sentinel]) + "\n", encoding="utf-8")
    with pytest.raises(ContractError) as exc_info:
        JsonlSource(path, variant="baseline").load()
    message = str(exc_info.value)
    assert sentinel not in message
    assert str(path) not in message
    assert path.name not in message
    assert "line 1" in message
    assert "object" in message.lower()
    assert "Traceback" not in message


def test_variant_mismatch_jsonl_error_is_content_free(tmp_path: Path) -> None:
    sentinel = "SEALED_HOLDOUT_JSONL_SENTINEL_9afa"
    path = tmp_path / f"{sentinel}.jsonl"
    payload = case_result(case_id="alpha", variant="baseline").model_dump(mode="json")
    payload["variant"] = sentinel
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    with pytest.raises(ContractError) as exc_info:
        JsonlSource(path, variant="candidate").load()
    message = str(exc_info.value)
    assert sentinel not in message
    assert str(path) not in message
    assert path.name not in message
    assert f"{sentinel!r}" not in message
    assert "line 1" in message
    assert "variant" in message.lower()
    assert "Traceback" not in message


def test_invalid_schema_jsonl_error_is_content_free(tmp_path: Path) -> None:
    sentinel = "SEALED_HOLDOUT_JSONL_SENTINEL_9afa"
    path = tmp_path / f"{sentinel}.jsonl"
    path.write_text(
        json.dumps(
            {
                "case_id": sentinel,
                "split": "holdout",
                "variant": "baseline",
                "output": sentinel,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError) as exc_info:
        JsonlSource(path, variant="baseline").load()
    message = str(exc_info.value)
    assert sentinel not in message
    assert str(path) not in message
    assert path.name not in message
    assert "line 1" in message
    assert "schema" in message.lower()
    assert "validation error" not in message.lower()
    assert "Traceback" not in message


def test_malformed_jsonl_error_is_content_free(tmp_path: Path) -> None:
    sentinel = "SEALED_HOLDOUT_JSONL_SENTINEL_9afa"
    path = tmp_path / "leaky.jsonl"
    path.write_text("{not-json " + sentinel + "\n", encoding="utf-8")
    with pytest.raises(ContractError, match="invalid JSON") as exc_info:
        JsonlSource(path, variant="baseline").load()
    message = str(exc_info.value)
    assert sentinel not in message
    assert "{not-json" not in message
    assert "line 1" in message
    assert "Traceback" not in message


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


def test_oversized_jsonl_fails_closed_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from randi.cli import main
    from randi.domain.paths import MAX_INPUT_BYTES

    path = tmp_path / "huge.jsonl"
    path.write_bytes(b"x" * (MAX_INPUT_BYTES + 1))
    with pytest.raises(ContractError, match="size limit") as exc_info:
        JsonlSource(path, variant="baseline").load()
    assert "Traceback" not in str(exc_info.value)
    code = main(
        [
            "compare",
            "--baseline",
            str(path),
            "--candidate",
            str(path),
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out
    assert "size limit" in captured.err


def test_deeply_nested_json_is_contract_error_without_payload(tmp_path: Path) -> None:
    path = tmp_path / "nested.jsonl"
    path.write_text("[" * 2000 + "0" + "]" * 2000 + "\n", encoding="utf-8")
    with pytest.raises(ContractError) as exc_info:
        JsonlSource(path, variant="baseline").load()
    message = str(exc_info.value)
    assert "[" * 20 not in message
    assert "Traceback" not in message


def test_json_loads_recursion_error_is_contract_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "row.jsonl"
    path.write_text("{}\n", encoding="utf-8")

    def boom(_text: str) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("randi.adapters.jsonl.json.loads", boom)
    with pytest.raises(ContractError, match="invalid JSON") as exc_info:
        JsonlSource(path, variant="baseline").load()
    assert "Traceback" not in str(exc_info.value)


def test_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    row = case_result(case_id="alpha", variant="candidate")
    path.write_text("\n" + row.model_dump_json() + "\n\n", encoding="utf-8")
    loaded = JsonlSource(path, variant="candidate").load()
    assert len(loaded) == 1
