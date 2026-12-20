"""Deterministic structured extractor (no LLM). Used as `randi run` argv.

Stdin is a JSON object with a ``text`` field (the sealed case input).
Stdout is canonical JSON ``{"amount": int|null, "vendor": str|null}``.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

AMOUNT_RE = re.compile(r"TOTAL\s+(-?\d+)\b")


def extract(
    payload: Mapping[str, object], config: Mapping[str, object]
) -> dict[str, object]:
    text = str(payload.get("text", ""))
    kind = str(config.get("kind", "baseline"))
    if kind == "lookup":
        table_obj = config.get("table", {})
        if not isinstance(table_obj, dict):
            return _hallucinate()
        table = cast(dict[str, object], table_obj)
        hit = table.get(text)
        if isinstance(hit, dict):
            typed = cast(dict[str, object], hit)
            return {
                "amount": typed.get("amount"),
                "vendor": typed.get("vendor"),
            }
        return _hallucinate()
    if kind == "pattern":
        amount_key = str(config.get("amount_key", "TOTAL"))
        amount: int | None = None
        if amount_key == "TOTAL":
            match = AMOUNT_RE.search(text)
            if match is not None:
                amount = int(match.group(1))
        vendor_keys_obj = config.get("vendor_keys", [])
        vendor_keys: list[str] = []
        if isinstance(vendor_keys_obj, list):
            vendor_keys = [str(item) for item in cast(list[object], vendor_keys_obj)]
        return {"amount": amount, "vendor": _vendor(text, vendor_keys)}
    return {"amount": None, "vendor": None}


def lookup_table(cases: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Memorize visible (text → expected) pairs. Holdout texts will miss."""
    table: dict[str, object] = {}
    for case in cases:
        text = str(case["text"])
        expected = case["expected"]
        if isinstance(expected, Mapping):
            table[text] = dict(cast(Mapping[str, object], expected))
        else:
            table[text] = expected
    return table


def load_config(path: Path) -> dict[str, object]:
    payload: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("extractor config must be a JSON object")
    return cast(dict[str, object], payload)


def dump_output(record: Mapping[str, object]) -> str:
    return json.dumps(
        dict(record),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _vendor(text: str, keys: list[str]) -> str | None:
    for key in keys:
        match = re.search(rf"{re.escape(key)}\s+(\S+)", text)
        if match is not None:
            token = match.group(1)
            if token == "none":
                return None
            return token
    return None


def _hallucinate() -> dict[str, object]:
    """Visible-only memorizer fallback: confident wrong structured output."""
    return {"amount": 1, "vendor": "memorized"}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: extract.py CONFIG.json", file=sys.stderr)
        return 2
    config = load_config(Path(args[0]))
    raw = sys.stdin.read()
    payload_obj: object = json.loads(raw)
    if not isinstance(payload_obj, dict):
        print("invalid stdin", file=sys.stderr)
        return 2
    payload = cast(dict[str, object], payload_obj)
    sys.stdout.write(dump_output(extract(payload, config)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
