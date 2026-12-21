"""Shared zero-dep artifact parsing helpers (DoS, paths, atomic write)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from tests.helpers import case_result

from randi.adapters.artifact_import import (
    MAX_CSV_COLUMNS,
    MAX_JSON_DEPTH,
    check_json_nesting_depth,
    pair_variants,
    parse_csv_rows,
    parse_json_value,
    parse_jsonl_objects,
    require_artifact_path,
    write_jsonl_atomic,
)
from randi.domain.errors import ContractError
from randi.domain.paths import MAX_INPUT_BYTES


def test_dotdot_path_is_rejected(tmp_path: Path) -> None:
    traversed = tmp_path / ".." / tmp_path.name / "x.json"
    with pytest.raises(ContractError, match=r"\.\."):
        require_artifact_path(traversed, what="import")


def test_symlink_input_is_rejected(tmp_path: Path) -> None:
    from randi.adapters.artifact_import import load_artifact_text

    target = tmp_path / "real.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(ContractError, match="symlink"):
        load_artifact_text(link, what="import")


def test_json_depth_cap_rejects_129_and_allows_128() -> None:
    allowed = "{" * MAX_JSON_DEPTH + "}" * MAX_JSON_DEPTH
    check_json_nesting_depth(allowed, what="import")
    too_deep = "{" * (MAX_JSON_DEPTH + 1) + "}" * (MAX_JSON_DEPTH + 1)
    with pytest.raises(ContractError, match="nesting"):
        check_json_nesting_depth(too_deep, what="import")


def test_braces_inside_strings_do_not_count_as_nesting() -> None:
    payload = json.dumps({"case_id": "{" * 200, "passed": True})
    check_json_nesting_depth(payload, what="import")
    parsed = parse_json_value(payload, what="import")
    assert isinstance(parsed, dict)


def test_huge_integer_is_content_free_value_error() -> None:
    digits = "1" * 4301
    text = "[" + digits + "]"
    with pytest.raises(ContractError, match="malformed") as exc_info:
        parse_json_value(text, what="import")
    assert digits not in str(exc_info.value)


def test_jsonl_line_and_count_caps() -> None:
    from randi.adapters.artifact_import import MAX_JSONL_LINES, MAX_LINE_BYTES

    long_line = "{" + "a" * (MAX_LINE_BYTES + 8)
    with pytest.raises(ContractError, match="line"):
        parse_jsonl_objects(long_line + "\n", what="import")
    too_many = "\n".join(["{}"] * (MAX_JSONL_LINES + 1)) + "\n"
    with pytest.raises(ContractError, match="line"):
        parse_jsonl_objects(too_many, what="import")


def test_oversize_payload_is_rejected(tmp_path: Path) -> None:
    from randi.adapters.artifact_import import load_artifact_text

    path = tmp_path / "huge.json"
    path.write_bytes(b"x" * (MAX_INPUT_BYTES + 1))
    with pytest.raises(ContractError, match="size limit"):
        load_artifact_text(path, what="import")


def test_atomic_write_refuses_symlink_and_replaces_regular_file(
    tmp_path: Path,
) -> None:
    dest = tmp_path / "out.jsonl"
    rows = (case_result(case_id="a", variant="baseline"),)
    write_jsonl_atomic(dest, rows)
    assert dest.read_text(encoding="utf-8").startswith("{")
    leftovers = list(tmp_path.glob(".*tmp")) + list(tmp_path.glob("*.tmp"))
    assert leftovers == []

    target = tmp_path / "secret.jsonl"
    target.write_text("UNCHANGED_SECRET\n", encoding="utf-8")
    link = tmp_path / "link-out.jsonl"
    link.symlink_to(target)
    with pytest.raises(ContractError, match="symlink"):
        write_jsonl_atomic(link, rows)
    assert target.read_text(encoding="utf-8") == "UNCHANGED_SECRET\n"


def test_nan_inf_helpers_reject() -> None:
    from randi.adapters.artifact_import import (
        optional_nonneg_float,
        optional_nonneg_int,
    )

    with pytest.raises(ContractError, match="finite"):
        optional_nonneg_float(math.nan, what="latency_ms")
    with pytest.raises(ContractError, match="finite"):
        optional_nonneg_float(math.inf, what="cost_usd")
    with pytest.raises(ContractError, match=">= 0"):
        optional_nonneg_float(-1.0, what="cost_usd")
    with pytest.raises(ContractError, match="integer"):
        optional_nonneg_int(-1, what="tokens_in")
    assert optional_nonneg_float(None, what="latency_ms") is None
    assert optional_nonneg_int(4, what="tokens_in") == 4


def test_json_nan_and_infinity_are_rejected() -> None:
    for text in ("NaN", "Infinity", "-Infinity", '{"x": NaN}', '{"x": Infinity}'):
        with pytest.raises(ContractError, match="malformed"):
            parse_json_value(text, what="import")


def test_jsonl_non_object_and_truncated_lines_are_rejected() -> None:
    with pytest.raises(ContractError, match="object"):
        parse_jsonl_objects("[1]\n", what="import")
    with pytest.raises(ContractError, match="malformed"):
        parse_jsonl_objects('{"case_id":\n', what="import")


def test_csv_duplicate_headers_column_cap_and_ragged_rows() -> None:
    with pytest.raises(ContractError, match="duplicate"):
        parse_csv_rows("a,a\n1,2\n", what="import")
    too_many = ",".join(f"c{i}" for i in range(MAX_CSV_COLUMNS + 1)) + "\n"
    too_many += ",".join("0" for _ in range(MAX_CSV_COLUMNS + 1)) + "\n"
    with pytest.raises(ContractError, match="columns"):
        parse_csv_rows(too_many, what="import")
    with pytest.raises(ContractError, match="columns"):
        parse_csv_rows("a,b\n1\n", what="import")


def test_pair_variants_rejects_slice_mismatch() -> None:
    baseline = (case_result(case_id="a", variant="baseline", slices=("lang:en",)),)
    candidate = (case_result(case_id="a", variant="candidate", slices=("lang:de",)),)
    with pytest.raises(ContractError, match="slices"):
        pair_variants(baseline, candidate)


def test_atomic_write_oserror_preserves_target_and_cleans_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "out.jsonl"
    dest.write_text("ORIGINAL\n", encoding="utf-8")
    rows = (case_result(case_id="a", variant="baseline"),)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("randi.adapters.artifact_import.os.replace", boom)
    with pytest.raises(ContractError, match="cannot write"):
        write_jsonl_atomic(dest, rows)
    assert dest.read_text(encoding="utf-8") == "ORIGINAL\n"
    leftovers = [path for path in tmp_path.iterdir() if path.name.endswith(".tmp")]
    assert leftovers == []
