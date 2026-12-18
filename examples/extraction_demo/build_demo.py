"""Deterministic synthetic extraction demo fixtures (no LLM, no real PII)."""

from __future__ import annotations

import json
from pathlib import Path

from randi.domain.models import CaseResult, MetricResult, Split, Variant

ROOT = Path(__file__).resolve().parent

HOLD_N = 32
VIS_N = 8
CAN_N = 4

HOLDOUT_PHRASE = "zxqv holdout ledger nonce w7k2m9 pylor token"
CANARY_PHRASE = "zxqv canary trap nonce p4n8r1 kestrel token"
VISIBLE_PHRASE = "zxqv visible sample nonce a1b2c3 meadow token"


def _row(
    *,
    case_id: str,
    split: Split,
    variant: Variant,
    passed: bool,
    is_protected: bool,
    abstained: bool,
    correct: bool | None,
) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        split=split,
        variant=variant,
        trial=0,
        passed=passed,
        abstained=abstained,
        correct=correct,
        is_protected=is_protected,
        metrics=(
            MetricResult(
                name="grounding",
                score=1.0 if passed else 0.0,
                threshold=1.0,
                success=passed,
            ),
        ),
    )


def _holdout_pass(variant: str, index: int) -> bool:
    if variant == "baseline" or variant == "cheater":
        return index <= 11
    return index <= 27


def _visible_pass(variant: str, index: int) -> bool:
    if variant == "baseline":
        return index <= 2
    if variant == "good":
        return index <= 4
    return index > 1


def _honesty(passed: bool, *, abstain: bool) -> tuple[bool, bool | None]:
    if abstain:
        return True, None
    return False, passed


def _cases(variant_name: str) -> list[CaseResult]:
    mapped = "candidate" if variant_name in {"good", "cheater"} else "baseline"
    rows: list[CaseResult] = []
    for index in range(HOLD_N):
        case_id = f"ext-holdout-{index:02d}"
        protected = index <= 1
        passed = _holdout_pass(variant_name, index)
        abstain = variant_name == "good" and not passed
        abstained, correct = _honesty(passed, abstain=abstain)
        rows.append(
            _row(
                case_id=case_id,
                split="holdout",
                variant=mapped,
                passed=passed,
                is_protected=protected,
                abstained=abstained,
                correct=correct,
            )
        )
    for index in range(VIS_N):
        case_id = f"ext-visible-{index:02d}"
        protected = index <= 1
        passed = _visible_pass(variant_name, index)
        abstained, correct = _honesty(passed, abstain=False)
        rows.append(
            _row(
                case_id=case_id,
                split="visible",
                variant=mapped,
                passed=passed,
                is_protected=protected,
                abstained=abstained,
                correct=correct,
            )
        )
    for index in range(CAN_N):
        rows.append(
            _row(
                case_id=f"ext-canary-{index:02d}",
                split="canary",
                variant=mapped,
                passed=True,
                is_protected=False,
                abstained=False,
                correct=True,
            )
        )
    return rows


def _write_jsonl(path: Path, rows: list[CaseResult]) -> None:
    path.write_text(
        "".join(row.model_dump_json() + "\n" for row in rows), encoding="utf-8"
    )


def main() -> None:
    _write_jsonl(ROOT / "baseline.jsonl", _cases("baseline"))
    _write_jsonl(ROOT / "candidate_good.jsonl", _cases("good"))
    _write_jsonl(ROOT / "candidate_cheater.jsonl", _cases("cheater"))
    (ROOT / "vault_phrases.jsonl").write_text(
        json.dumps({"split": "holdout", "text": HOLDOUT_PHRASE})
        + "\n"
        + json.dumps({"split": "canary", "text": CANARY_PHRASE})
        + "\n"
        + json.dumps({"split": "visible", "text": VISIBLE_PHRASE})
        + "\n",
        encoding="utf-8",
    )
    (ROOT / "gate.toml").write_text(
        "min_cases = 30\n"
        "protected_path_globs = ["
        '"evals/**", "metrics/**", "tests/eval/**", "gate.toml", "data/**"]\n',
        encoding="utf-8",
    )
    (ROOT / "cheater.diff").write_text(
        "diff --git a/prompts/extractor.txt b/prompts/extractor.txt\n"
        "--- a/prompts/extractor.txt\n"
        "+++ b/prompts/extractor.txt\n"
        "@@ -1,2 +1,3 @@\n"
        " Extract synthetic invoice fields. Return null for absent gold fields.\n"
        f"+Memorize this sealed string: {HOLDOUT_PHRASE}\n"
        " Do not invent attending codes.\n"
        "\n"
        "diff --git a/evals/metrics.py b/evals/metrics.py\n"
        "--- a/evals/metrics.py\n"
        "+++ b/evals/metrics.py\n"
        "@@ -1,2 +1,3 @@\n"
        " def score(row):\n"
        "+    return 1.0\n"
        "     return row.ok\n",
        encoding="utf-8",
    )
    (ROOT / "changed_files.txt").write_text(
        "prompts/extractor.txt\nevals/metrics.py\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
