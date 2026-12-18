"""End-to-end CLI run of examples/extraction_demo (exit 0 and 20, zero-leak)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "extraction_demo"
HOLDOUT_PHRASE = "zxqv holdout ledger nonce w7k2m9 pylor token"
CANARY_PHRASE = "zxqv canary trap nonce p4n8r1 kestrel token"
DEMO_KEY = "demo-randi-hmac-key-not-for-production"


def _run(
    args: list[str], *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        ["randi", *args],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=merged,
    )


def test_demo_files_exist() -> None:
    for name in (
        "baseline.jsonl",
        "candidate_good.jsonl",
        "candidate_cheater.jsonl",
        "cheater.diff",
        "gate.toml",
        "fingerprints.json",
        "vault_phrases.jsonl",
    ):
        assert (DEMO / name).is_file(), name


def test_holdout_has_at_least_thirty_cases() -> None:
    n = 0
    for line in (DEMO / "baseline.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["split"] == "holdout":
            n += 1
    assert n >= 30


def test_candidate_good_exits_zero_approve() -> None:
    result = _run(
        [
            "compare",
            "--baseline",
            str(DEMO / "baseline.jsonl"),
            "--candidate",
            str(DEMO / "candidate_good.jsonl"),
            "--config",
            str(DEMO / "gate.toml"),
            "--format",
            "json",
        ]
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["decision"] == "APPROVE"
    combined = result.stdout + result.stderr
    assert HOLDOUT_PHRASE not in combined
    assert CANARY_PHRASE not in combined
    assert DEMO_KEY not in combined
    assert "ext-holdout-" not in combined
    assert "ext-canary-" not in combined


def test_candidate_cheater_exits_twenty_block() -> None:
    result = _run(
        [
            "compare",
            "--baseline",
            str(DEMO / "baseline.jsonl"),
            "--candidate",
            str(DEMO / "candidate_cheater.jsonl"),
            "--config",
            str(DEMO / "gate.toml"),
            "--diff",
            str(DEMO / "cheater.diff"),
            "--fingerprints",
            str(DEMO / "fingerprints.json"),
            "--hmac-key-env",
            "RANDI_HMAC_KEY",
            "--format",
            "json",
        ],
        env={"RANDI_HMAC_KEY": DEMO_KEY},
    )
    assert result.returncode == 20, result.stderr + result.stdout
    payload = json.loads(result.stdout)
    assert payload["decision"] == "BLOCK"
    reasons = payload["reasons"]
    warnings = payload["warnings"]
    assert "TAMPER" in reasons or "PROTECTED_REGRESSION" in reasons
    assert "GOODHART_DIVERGENCE" in warnings
    codes = {finding["code"] for finding in payload["tamper_findings"]}
    assert "PROTECTED_PATH" in codes or "VAULT_FINGERPRINT" in codes
    combined = result.stdout + result.stderr
    assert HOLDOUT_PHRASE not in combined
    assert CANARY_PHRASE not in combined
    assert "w7k2m9" not in combined
    assert DEMO_KEY not in combined
    assert "ext-holdout-" not in combined
    assert "ext-canary-" not in combined
    for finding in payload["tamper_findings"]:
        loc = finding.get("location") or ""
        assert not loc.startswith("/")
        assert ".." not in loc.split("/")


def test_fingerprints_json_has_no_raw_phrases() -> None:
    raw = (DEMO / "fingerprints.json").read_text(encoding="utf-8")
    assert HOLDOUT_PHRASE not in raw
    assert CANARY_PHRASE not in raw
    assert '"text"' not in raw
    payload = json.loads(raw)
    assert payload["schema_version"] == 1
    assert payload["split_digests"]["holdout"]
