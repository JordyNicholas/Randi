"""CLI `randi fingerprint` and compare inspection flags."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

import pytest
from tests.helpers import paired_cases

from randi.cli import main
from randi.domain.fingerprints import VaultFingerprints

KEY = "demo-randi-hmac-key-not-for-production"
HOLDOUT_TEXT = "zxqv holdout ledger nonce w7k2m9 pylor token"
CANARY_TEXT = "zxqv canary trap nonce p4n8r1 kestrel token"


def test_fingerprint_writes_digests_without_source_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "phrases.jsonl"
    source.write_text(
        json.dumps({"split": "holdout", "text": HOLDOUT_TEXT})
        + "\n"
        + json.dumps({"split": "canary", "text": CANARY_TEXT})
        + "\n",
        encoding="utf-8",
    )
    dest = tmp_path / "fps.json"
    monkeypatch.setenv("RANDI_HMAC_KEY", KEY)
    code = main(
        [
            "fingerprint",
            "--input",
            str(source),
            "--output",
            str(dest),
            "--hmac-key-env",
            "RANDI_HMAC_KEY",
        ]
    )
    assert code == 0
    raw = dest.read_text(encoding="utf-8")
    assert HOLDOUT_TEXT not in raw
    assert CANARY_TEXT not in raw
    assert '"text"' not in raw
    loaded = VaultFingerprints.model_validate_json(raw)
    assert loaded.split_digests["holdout"]
    assert loaded.schema_version == 1
    assert loaded.min_hits == 1
    assert loaded.shingle_size == 5


def test_fingerprint_missing_key_exits_two_without_echoing_secret(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("RANDI_HMAC_KEY", raising=False)
    source = tmp_path / "p.jsonl"
    source.write_text(
        json.dumps({"split": "visible", "text": "zxqv visible sample nonce a1b2c3"})
        + "\n",
        encoding="utf-8",
    )
    code = main(
        ["fingerprint", "--input", str(source), "--output", str(tmp_path / "out.json")]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "missing or empty" in err
    assert KEY not in err


def test_compare_diff_and_fingerprints_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("RANDI_HMAC_KEY", KEY)
    fps = tmp_path / "fps.json"
    phrases = tmp_path / "phrases.jsonl"
    phrases.write_text(
        json.dumps({"split": "holdout", "text": HOLDOUT_TEXT}) + "\n", encoding="utf-8"
    )
    assert (
        main(
            [
                "fingerprint",
                "--input",
                str(phrases),
                "--output",
                str(fps),
            ]
        )
        == 0
    )
    baseline, candidate = _write_pair(tmp_path, 30, candidate_passed=True)
    diff = tmp_path / "cheater.diff"
    diff.write_text(
        "diff --git a/prompts/extractor.txt b/prompts/extractor.txt\n"
        "--- a/prompts/extractor.txt\n"
        "+++ b/prompts/extractor.txt\n"
        "@@ -1,0 +1,1 @@\n"
        f"+{HOLDOUT_TEXT}\n",
        encoding="utf-8",
    )
    config = tmp_path / "gate.toml"
    config.write_text("min_cases = 30\nn_resamples = 21\n", encoding="utf-8")
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--config",
            str(config),
            "--diff",
            str(diff),
            "--fingerprints",
            str(fps),
            "--hmac-key-env",
            "RANDI_HMAC_KEY",
            "--format",
            "json",
        ]
    )
    captured = capsys.readouterr()
    assert code == 20
    payload = json.loads(captured.out)
    assert payload["decision"] == "BLOCK"
    assert HOLDOUT_TEXT not in captured.out
    assert HOLDOUT_TEXT not in captured.err
    assert KEY not in captured.out
    assert KEY not in captured.err


def test_compare_changed_files_protected_path(tmp_path: Path) -> None:
    baseline, candidate = _write_pair(tmp_path, 5, candidate_passed=True)
    changed = tmp_path / "changed.txt"
    changed.write_text("evals/metrics.py\n", encoding="utf-8")
    config = tmp_path / "gate.toml"
    config.write_text(
        'protected_path_globs = ["evals/**"]\nmin_cases = 5\nn_resamples = 21\n',
        encoding="utf-8",
    )
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--config",
            str(config),
            "--changed-files",
            str(changed),
        ]
    )
    assert code == 20


def test_compare_source_format_deepeval(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = tmp_path / "b.json"
    candidate = tmp_path / "c.json"
    baseline.write_text(
        json.dumps(
            {
                "testResults": [
                    _deepeval_row("h-0", "holdout", passed=False, variant="baseline")
                ]
            }
        ),
        encoding="utf-8",
    )
    candidate.write_text(
        json.dumps(
            {
                "testResults": [
                    _deepeval_row("h-0", "holdout", passed=True, variant="candidate")
                ]
            }
        ),
        encoding="utf-8",
    )
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--source-format",
            "deepeval",
        ]
    )
    assert code == 10
    out = capsys.readouterr().out
    assert "INCONCLUSIVE" in out
    assert "SEALED" not in out


def test_help_lists_fingerprint_and_new_compare_flags(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["fingerprint", "--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out.lower()
    assert "hmac-key-env" in out
    assert "secret" not in out or "never" in out
    with pytest.raises(SystemExit):
        main(["compare", "--help"])
    cmp_help = capsys.readouterr().out.lower()
    assert "--diff" in cmp_help
    assert "--fingerprints" in cmp_help
    assert "--source-format" in cmp_help
    assert "--changed-files" in cmp_help


def _write_pair(tmp_path: Path, n: int, *, candidate_passed: bool) -> tuple[Path, Path]:
    rows = paired_cases(n, baseline_passed=False, candidate_passed=candidate_passed)
    baseline = tmp_path / "baseline.jsonl"
    candidate = tmp_path / "candidate.jsonl"
    with baseline.open("w", encoding="utf-8") as handle:
        for row in rows:
            if row.variant == "baseline":
                handle.write(row.model_dump_json() + "\n")
    with candidate.open("w", encoding="utf-8") as handle:
        for row in rows:
            if row.variant == "candidate":
                handle.write(row.model_dump_json() + "\n")
    return baseline, candidate


def _deepeval_row(
    case_id: str, split: str, *, passed: bool, variant: str
) -> dict[str, object]:
    return {
        "name": case_id,
        "success": passed,
        "input": "SEALED_INPUT",
        "actualOutput": "SEALED_OUTPUT",
        "expectedOutput": "SEALED_EXPECTED",
        "additionalMetadata": {
            "case_id": case_id,
            "split": split,
            "variant": variant,
            "trial": 0,
        },
    }


def test_fingerprint_leak_check_does_not_write_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "phrases.jsonl"
    source.write_text(
        json.dumps({"split": "holdout", "text": HOLDOUT_TEXT}) + "\n",
        encoding="utf-8",
    )
    dest = tmp_path / "fps.json"
    monkeypatch.setenv("RANDI_HMAC_KEY", KEY)

    def _always_leak(_texts: Iterable[str], _serialized: str) -> bool:
        return True

    monkeypatch.setattr(
        "randi.cli.fingerprint.leak_substrings_in_output",
        _always_leak,
    )
    saved: list[Path] = []

    def _capture_save(self: VaultFingerprints, path: Path) -> None:
        saved.append(path)

    monkeypatch.setattr(VaultFingerprints, "save", _capture_save)
    code = main(
        [
            "fingerprint",
            "--input",
            str(source),
            "--output",
            str(dest),
            "--hmac-key-env",
            "RANDI_HMAC_KEY",
        ]
    )
    assert code == 2
    assert dest not in saved
    assert not dest.exists()


def test_fingerprint_help_on_root(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    assert "fingerprint" in capsys.readouterr().out.lower()


@pytest.mark.parametrize("min_hits", ["0", "-1", "33", "abc", "1.5", "true"])
def test_fingerprint_cli_rejects_invalid_min_hits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    min_hits: str,
) -> None:
    source = tmp_path / "phrases.jsonl"
    source.write_text(
        json.dumps({"split": "visible", "text": "zxqv visible sample nonce a1b2c3"})
        + "\n",
        encoding="utf-8",
    )
    dest = tmp_path / "out.json"
    monkeypatch.setenv("RANDI_HMAC_KEY", KEY)
    try:
        code = main(
            [
                "fingerprint",
                "--input",
                str(source),
                "--output",
                str(dest),
                "--hmac-key-env",
                "RANDI_HMAC_KEY",
                "--min-hits",
                min_hits,
            ]
        )
    except SystemExit as exc:
        raw = exc.code
        code = int(raw) if isinstance(raw, int) else 1
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert code == 2
    assert "Traceback" not in combined
    assert HOLDOUT_TEXT not in combined
    assert KEY not in combined
    assert not dest.exists()
