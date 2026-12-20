"""Reproduce HMAC shingle FPR/TPR calibration (ADR 0011). Token-free."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from examples.shingle_calibration.sweep import (
    production_cell,
    run_calibration,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Sweep (shingle_size, min_hits) on a labeled synthetic corpus and "
            "print FPR/TPR with 95% Wilson intervals. Never prints holdout "
            "plaintext or HMAC digests. Not a universal production FPR guarantee."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the public JSON report instead of the markdown table",
    )
    args = parser.parse_args(argv)
    report = run_calibration()
    if args.json:
        sys.stdout.write(report.public_json())
    else:
        chosen = production_cell(report)
        sys.stdout.write("HMAC shingle calibration (synthetic corpus, ADR 0011)\n")
        sys.stdout.write(
            f"holdout={report.n_holdout} negatives={report.n_negative} "
            f"positives={report.n_positive}\n"
        )
        sys.stdout.write(
            "chosen defaults: "
            f"k={report.chosen_shingle_size} min_hits={report.chosen_min_hits} "
            f"(FPR={chosen.confusion.fpr:.4f}, TPR={chosen.confusion.tpr:.4f})\n"
        )
        sys.stdout.write(report.markdown_table())
        sys.stdout.write("\nLimitations:\n")
        for line in report.limitations:
            sys.stdout.write(f"- {line}\n")
        sys.stdout.write(
            "fp_by_category at chosen defaults: "
            f"{json.dumps(dict(chosen.confusion.fp_by_category), sort_keys=True)}\n"
        )
        for cell in report.cells:
            if cell.confusion.fp == 0:
                continue
            sys.stdout.write(
                f"fp_by_category k={cell.shingle_size} min_hits={cell.min_hits}: "
                f"{json.dumps(dict(cell.confusion.fp_by_category), sort_keys=True)}\n"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
