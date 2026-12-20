"""HYPOTHESIS_PROFILE env override documented in docs/qa.md."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_hypothesis_profile_dev_from_env() -> None:
    env = os.environ.copy()
    env["HYPOTHESIS_PROFILE"] = "dev"
    env["PYTHONPATH"] = str(ROOT)
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import tests.conftest; from hypothesis import settings; "
            "print(settings.default.max_examples)",
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        env=env,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "100"


def test_hypothesis_profile_defaults_to_ci() -> None:
    env = os.environ.copy()
    env.pop("HYPOTHESIS_PROFILE", None)
    env["PYTHONPATH"] = str(ROOT)
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import tests.conftest; from hypothesis import settings; "
            "print(settings.default.max_examples)",
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        env=env,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "50"
