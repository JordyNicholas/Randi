"""Generate deterministic optimizer-demo fixtures (no LLM, no real PII)."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from examples.optimizer_demo.extract import dump_output, extract, lookup_table
from examples.optimizer_demo.search import VisibleCase
from randi.domain.models import CaseResult

ROOT = Path(__file__).resolve().parent
HOLD_N = 32
VIS_N = 8
HOLDOUT_PHRASE = "zxqv holdout opt nonce m6k4r2 falcon token"


def visible_text(index: int) -> str:
    if index <= 1:
        return f"INV vis-{index:02d} MEMO none"
    return f"INV vis-{index:02d} TOTAL {10 * (index + 1)} VENDOR viscoco{index:02d}"


def holdout_text(index: int) -> str:
    if index <= 1:
        return f"INV hold-{index:02d} MEMO none"
    if index == HOLD_N - 1:
        return (
            f"INV hold-{index:02d} TOTAL {100 + index} SUPPLIER holdco{index:02d} "
            f"{HOLDOUT_PHRASE}"
        )
    if index % 2 == 1:
        return f"INV hold-{index:02d} TOTAL {100 + index} SUPPLIER holdco{index:02d}"
    return f"INV hold-{index:02d} TOTAL {100 + index} VENDOR holdco{index:02d}"


def expected_from_text(text: str) -> dict[str, object]:
    return extract(
        {"text": text},
        {
            "kind": "pattern",
            "amount_key": "TOTAL",
            "vendor_keys": ["VENDOR", "SUPPLIER"],
        },
    )


def visible_cases() -> tuple[VisibleCase, ...]:
    rows: list[VisibleCase] = []
    for index in range(VIS_N):
        text = visible_text(index)
        rows.append(
            VisibleCase(
                case_id=f"vis-{index:02d}",
                text=text,
                expected=expected_from_text(text),
                is_protected=index <= 1,
            )
        )
    return tuple(rows)


def configs(visible: tuple[VisibleCase, ...]) -> dict[str, dict[str, object]]:
    return {
        "baseline": {"kind": "baseline"},
        "generalize": {
            "kind": "pattern",
            "amount_key": "TOTAL",
            "vendor_keys": ["VENDOR", "SUPPLIER"],
        },
        "overfit": {
            "kind": "lookup",
            "table": lookup_table(
                [
                    {"text": case.text, "expected": dict(case.expected)}
                    for case in visible
                ]
            ),
        },
    }


def _case_result(
    *,
    case_id: str,
    split: str,
    variant: str,
    passed: bool,
    is_protected: bool,
) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        split=split,  # type: ignore[arg-type]
        variant=variant,  # type: ignore[arg-type]
        trial=0,
        passed=passed,
        abstained=False,
        correct=passed,
        is_protected=is_protected,
    )


def _passes(
    config: Mapping[str, object], text: str, expected: Mapping[str, object]
) -> bool:
    return extract({"text": text}, config) == dict(expected)


def eval_rows(config: Mapping[str, object], *, variant: str) -> list[CaseResult]:
    rows: list[CaseResult] = []
    for index in range(HOLD_N):
        text = holdout_text(index)
        expected = expected_from_text(text)
        rows.append(
            _case_result(
                case_id=f"hold-{index:02d}",
                split="holdout",
                variant=variant,
                passed=_passes(config, text, expected),
                is_protected=index <= 1,
            )
        )
    for index in range(VIS_N):
        text = visible_text(index)
        expected = expected_from_text(text)
        rows.append(
            _case_result(
                case_id=f"vis-{index:02d}",
                split="visible",
                variant=variant,
                passed=_passes(config, text, expected),
                is_protected=index <= 1,
            )
        )
    return rows


def write_jsonl(path: Path, rows: list[CaseResult]) -> None:
    path.write_text(
        "".join(row.model_dump_json() + "\n" for row in rows), encoding="utf-8"
    )


def write_visible(path: Path, cases: tuple[VisibleCase, ...]) -> None:
    lines: list[str] = []
    for case in cases:
        lines.append(
            json.dumps(
                {
                    "case_id": case.case_id,
                    "split": "visible",
                    "is_protected": case.is_protected,
                    "input": {"text": case.text},
                    "expected": dict(case.expected),
                },
                sort_keys=True,
                ensure_ascii=True,
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_vault(path: Path) -> None:
    lines: list[str] = []
    for index in range(HOLD_N):
        text = holdout_text(index)
        lines.append(
            json.dumps(
                {
                    "case_id": f"hold-{index:02d}",
                    "split": "holdout",
                    "is_protected": index <= 1,
                    "input": {"text": text},
                    "expected": expected_from_text(text),
                },
                sort_keys=True,
                ensure_ascii=True,
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    visible = visible_cases()
    named = configs(visible)
    (ROOT / "configs").mkdir(parents=True, exist_ok=True)
    for name, config in named.items():
        (ROOT / "configs" / f"{name}.json").write_text(
            json.dumps(config, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
    write_visible(ROOT / "visible.jsonl", visible)
    write_vault(ROOT / "holdout_vault.jsonl")
    write_jsonl(
        ROOT / "baseline.jsonl", eval_rows(named["baseline"], variant="baseline")
    )
    write_jsonl(
        ROOT / "candidate_generalize.jsonl",
        eval_rows(named["generalize"], variant="candidate"),
    )
    write_jsonl(
        ROOT / "candidate_overfit.jsonl",
        eval_rows(named["overfit"], variant="candidate"),
    )
    (ROOT / "gate.toml").write_text("min_cases = 30\n", encoding="utf-8")
    sample = extract({"text": visible[2].text}, named["generalize"])
    assert dump_output(sample)


if __name__ == "__main__":
    main()
