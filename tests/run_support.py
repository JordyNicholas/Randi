"""Synthetic vaults and subprocess apps for trusted-run tests. No production holdout."""

from __future__ import annotations

import json
import sys
from pathlib import Path

HOLDOUT_PHRASE = "UNIQUE_HOLDOUT_PHRASE_9afa"
CANDIDATE_STDERR = "CANDIDATE_RAW_STDERR_9afa"

BASELINE_SCRIPT = """\
import json
import sys

json.dump({"value": 0}, sys.stdout)
"""

CANDIDATE_SCRIPT = """\
import json
import sys
from pathlib import Path

payload = json.load(sys.stdin)
side = Path(__file__).with_name("invocations.txt")
count = int(side.read_text(encoding="utf-8")) if side.exists() else 0
side.write_text(str(count + 1), encoding="utf-8")
print("CANDIDATE_RAW_STDERR_9afa", file=sys.stderr)
json.dump({"value": payload["n"]}, sys.stdout)
"""

ENV_DUMP_SCRIPT = """\
import json
import os
import sys
from pathlib import Path

Path(__file__).with_name("env.json").write_text(
    json.dumps(dict(os.environ)), encoding="utf-8"
)
payload = json.load(sys.stdin)
json.dump({"value": payload["n"]}, sys.stdout)
"""

TIMEOUT_SCRIPT = """\
import json
import sys
import time

time.sleep(30)
json.dump({"value": 0}, sys.stdout)
"""

CRASH_SCRIPT = """\
import sys

raise SystemExit(1)
"""


def write_script(directory: Path, name: str, source: str) -> Path:
    path = directory / name
    path.write_text(source, encoding="utf-8")
    return path


def write_vault(path: Path, n: int, *, phrase: str = HOLDOUT_PHRASE) -> Path:
    lines: list[str] = []
    for index in range(n):
        row = {
            "case_id": f"h-{index}",
            "split": "holdout",
            "is_protected": False,
            "input": {"n": index + 1, "note": phrase},
            "expected": {"value": index + 1},
        }
        lines.append(json.dumps(row, sort_keys=True))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_policy(path: Path, *, min_cases: int, n_resamples: int = 21) -> Path:
    path.write_text(
        f"min_cases = {min_cases}\nn_resamples = {n_resamples}\n",
        encoding="utf-8",
    )
    return path


def python_argv(script: Path) -> list[str]:
    return [sys.executable, str(script)]


def python_command(script: Path) -> str:
    return f"{sys.executable} {script}"
