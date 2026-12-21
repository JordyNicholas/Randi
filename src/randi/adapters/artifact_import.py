"""Shared stdlib-only helpers for zero-dep eval artifact importers (ADR 0014)."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import math
import os
import re
import secrets
import stat
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from randi.adapters.deepeval_ids import require_stable_case_id
from randi.domain.errors import ContractError
from randi.domain.models import (
    IDENTIFIER_PATTERN,
    CaseResult,
    MetricResult,
    Split,
    Variant,
)
from randi.domain.paths import read_text_limited, validate_fs_path

MAX_JSON_DEPTH = 128
MAX_JSONL_LINES = 100_000
MAX_LINE_BYTES = 1_048_576
MAX_CSV_ROWS = 100_000
MAX_CSV_CELL_BYTES = 65_536
MAX_CSV_COLUMNS = 256
_JSON_STRUCTURAL = re.compile(r'["{}\[\]]')


def require_artifact_path(path: Path, *, what: str) -> Path:
    """Validate a filesystem path and reject ``..`` components (content-free)."""
    validate_fs_path(path)
    if any(part == ".." for part in Path(os.fspath(path)).parts):
        raise ContractError(f"{what} must not contain '..'")
    return path


def load_artifact_text(path: Path, *, what: str) -> str:
    """Read an artifact with size cap, no symlink follow, no ``..`` traversal."""
    require_artifact_path(path, what=what)
    return read_text_limited(path, what=what, follow_symlinks=False)


def check_json_nesting_depth(
    text: str, *, what: str, max_depth: int = MAX_JSON_DEPTH
) -> None:
    """O(n) scan of JSON braces/brackets, ignoring quoted strings."""
    depth = 0
    in_string = False
    for match in _JSON_STRUCTURAL.finditer(text):
        char = match.group()
        index = match.start()
        if in_string:
            if char == '"' and not _quote_is_escaped(text, index):
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char in "{[":
            depth += 1
            if depth > max_depth:
                raise ContractError(f"{what} JSON nesting exceeds depth limit")
        elif char in "}]":
            depth -= 1


def _quote_is_escaped(text: str, index: int) -> bool:
    backslashes = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _reject_json_constant(_value: str) -> object:
    raise ValueError("non-RFC 8259 constant")


def _utf8_exceeds(text: str, cap: int) -> bool:
    if len(text) * 4 <= cap:
        return False
    return len(text.encode("utf-8")) > cap


def parse_json_value(text: str, *, what: str) -> object:
    check_json_nesting_depth(text, what=what)
    try:
        return json.loads(text, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ContractError(f"{what} is malformed JSON") from exc
    except RecursionError as exc:
        raise ContractError(f"{what} is malformed JSON") from exc
    except ValueError as exc:
        raise ContractError(f"{what} is malformed JSON") from exc


def parse_jsonl_objects(text: str, *, what: str) -> list[dict[str, object]]:
    lines = text.splitlines()
    if len(lines) > MAX_JSONL_LINES:
        raise ContractError(f"{what} has too many lines")
    rows: list[dict[str, object]] = []
    for line_no, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line:
            continue
        if _utf8_exceeds(line, MAX_LINE_BYTES):
            raise ContractError(f"{what} line {line_no} exceeds size limit")
        payload = parse_json_value(line, what=f"{what} line {line_no}")
        if not isinstance(payload, dict):
            raise ContractError(f"{what} line {line_no} must be an object")
        rows.append(cast(dict[str, object], payload))
    return rows


def parse_csv_rows(text: str, *, what: str) -> list[dict[str, str]]:
    previous_limit = csv.field_size_limit(MAX_CSV_CELL_BYTES)
    try:
        try:
            reader = csv.reader(io.StringIO(text))
            header_row = next(reader)
        except StopIteration as exc:
            raise ContractError(f"{what} is empty") from exc
        except csv.Error as exc:
            raise _csv_contract_error(what, exc) from exc
        names = [item.strip() for item in header_row]
        if not names or all(not name for name in names):
            raise ContractError(f"{what} is missing headers")
        if len(names) > MAX_CSV_COLUMNS:
            raise ContractError(f"{what} has too many columns")
        if len(set(names)) != len(names):
            raise ContractError(f"{what} has duplicate columns")
        records: list[dict[str, str]] = []
        try:
            for row in reader:
                if len(records) >= MAX_CSV_ROWS:
                    raise ContractError(f"{what} has too many rows")
                if len(row) > MAX_CSV_COLUMNS:
                    raise ContractError(f"{what} has too many columns")
                if len(row) != len(names):
                    raise ContractError(f"{what} row has the wrong number of columns")
                for cell in row:
                    if _utf8_exceeds(cell, MAX_CSV_CELL_BYTES):
                        raise ContractError(f"{what} cell exceeds size limit")
                records.append(dict(zip(names, row, strict=True)))
        except csv.Error as exc:
            raise _csv_contract_error(what, exc) from exc
        if not records:
            raise ContractError(f"{what} contained no rows")
        return records
    finally:
        csv.field_size_limit(previous_limit)


def _csv_contract_error(what: str, exc: csv.Error) -> ContractError:
    detail = str(exc).lower()
    if "field" in detail or "larger" in detail:
        return ContractError(f"{what} cell exceeds size limit")
    return ContractError(f"{what} is malformed CSV")


def optional_nonneg_float(value: object, *, what: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{what} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ContractError(f"{what} must be a finite number")
    if number < 0:
        raise ContractError(f"{what} must be >= 0")
    return number


def optional_nonneg_int(value: object, *, what: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{what} must be an integer >= 0")
    if value < 0:
        raise ContractError(f"{what} must be an integer >= 0")
    return value


def lookup_field(record: Mapping[str, object], field: str) -> object | None:
    if field in record:
        return record.get(field)
    for nest in ("metadata", "vars", "data"):
        blob = record.get(nest)
        if isinstance(blob, dict) and field in blob:
            nested = cast(dict[str, object], blob)
            return nested.get(field)
    test_case = record.get("testCase", record.get("test_case"))
    if isinstance(test_case, dict):
        case = cast(dict[str, object], test_case)
        if field in case:
            return case.get(field)
        for nest in ("metadata", "vars"):
            blob = case.get(nest)
            if isinstance(blob, dict) and field in blob:
                nested = cast(dict[str, object], blob)
                return nested.get(field)
    return None


def extract_slices(record: Mapping[str, object], field: str | None) -> tuple[str, ...]:
    if field is None or not field.strip():
        return ()
    value = lookup_field(record, field.strip())
    if value is None:
        return ()
    items: list[str]
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = []
        for item in cast(list[object], value):
            if not isinstance(item, str):
                raise ContractError("slice field must be a string or list of strings")
            items.append(item)
    else:
        raise ContractError("slice field must be a string or list of strings")
    seen: list[str] = []
    used: set[str] = set()
    for item in items:
        stripped = item.strip()
        if not stripped:
            continue
        if not IDENTIFIER_PATTERN.fullmatch(stripped):
            raise ContractError("slice identifier is invalid")
        if stripped in used:
            raise ContractError("duplicate slice identifier is not allowed")
        used.add(stripped)
        seen.append(stripped)
    return tuple(seen)


def first_case_id(*values: object) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def require_explicit_case_id(*values: object, what: str = "case_id") -> str:
    case_id = first_case_id(*values)
    if case_id is None:
        raise ContractError(f"explicit {what} is required; positional ids are rejected")
    return require_stable_case_id(case_id, what=what)


def assert_unique_case_ids(rows: Sequence[CaseResult], *, what: str) -> None:
    seen: set[str] = set()
    for row in rows:
        if row.case_id in seen:
            raise ContractError(f"{what} contains duplicate case_id values")
        seen.add(row.case_id)


def pair_variants(
    baseline: tuple[CaseResult, ...],
    candidate: tuple[CaseResult, ...],
) -> tuple[CaseResult, ...]:
    base_ids = {row.case_id for row in baseline}
    cand_ids = {row.case_id for row in candidate}
    if base_ids != cand_ids:
        raise ContractError("baseline and candidate case_id sets do not match")
    by_base = {row.case_id: row for row in baseline}
    for row in candidate:
        base = by_base[row.case_id]
        if base.split != row.split:
            raise ContractError("split must match across variants for a case_id")
        if base.slices != row.slices:
            raise ContractError("slices must match across variants for a case_id")
        if base.trial != row.trial:
            raise ContractError("trial must match across variants for a case_id")
    return (*baseline, *candidate)


def write_jsonl_atomic(path: Path, rows: Sequence[CaseResult]) -> None:
    dest = require_artifact_path(path, what="import output")
    if _is_symlink(dest):
        raise ContractError("import output must not be a symlink")
    parent = dest.parent
    if not parent.is_dir():
        raise ContractError("import output directory does not exist")
    tmp = parent / f".{dest.name}.{secrets.token_hex(8)}.tmp"
    fd = -1
    replaced = False
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(os.fspath(tmp), flags, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            for row in rows:
                handle.write(row.model_dump_json() + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if _is_symlink(dest):
            raise ContractError("import output must not be a symlink")
        os.replace(tmp, dest)
        replaced = True
        with contextlib.suppress(OSError):
            _fsync_directory(parent)
    except ContractError:
        raise
    except OSError as exc:
        raise ContractError("cannot write import output") from exc
    finally:
        if fd >= 0:
            os.close(fd)
        if not replaced:
            with contextlib.suppress(FileNotFoundError, OSError):
                tmp.unlink()


def mapped_metric(
    *,
    name: str,
    score: float | None = None,
    threshold: float | None = None,
    success: bool | None = None,
    error: str | None = None,
    what: str = "import",
) -> MetricResult:
    try:
        return MetricResult(
            name=name,
            score=score,
            threshold=threshold,
            success=success,
            error=error,
        )
    except (ValidationError, ValueError) as exc:
        raise ContractError(f"{what} failed schema mapping") from exc


def mapped_case(
    *,
    case_id: str,
    split: Split,
    variant: Variant,
    passed: bool | None,
    slices: tuple[str, ...],
    latency_ms: float | None = None,
    cost_usd: float | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    metrics: tuple[MetricResult, ...] = (),
    what: str = "import",
) -> CaseResult:
    try:
        return CaseResult(
            case_id=case_id,
            split=split,
            variant=variant,
            trial=0,
            passed=passed,
            slices=slices,
            latency_ms=latency_ms,
            cost_usd=cost_usd,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            metrics=metrics,
        )
    except (ValidationError, ValueError) as exc:
        raise ContractError(f"{what} failed schema mapping") from exc


def _fsync_directory(path: Path) -> None:
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    fd = os.open(os.fspath(path), flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _is_symlink(path: Path) -> bool:
    try:
        return stat.S_ISLNK(os.lstat(path).st_mode)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ContractError("cannot access path") from exc


def as_object_dict(payload: object, *, what: str) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise ContractError(f"{what} must be an object")
    return cast(dict[str, object], payload)
