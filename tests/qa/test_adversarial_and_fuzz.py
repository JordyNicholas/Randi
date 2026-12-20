"""Adversarial contamination, zero-leak audits, JSON-RPC fuzz, oversized inputs."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import pytest
from examples.shingle_calibration.sweep import production_cell, run_calibration
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from tests.helpers import paired_cases
from tests.mcp_support import initialize_request, object_dict
from tests.qa.support import (
    CF_CHARS,
    HMAC_KEY,
    HOLDOUT_PLAINTEXT,
    INVISIBLE_NON_CF,
    assert_zero_leak,
    mcp_server,
    write_oversize,
)
from tests.run_support import HOLDOUT_PHRASE, write_vault

from randi.adapters.jsonl import JsonlSource
from randi.adapters.mcp_stdio import PARSE_ERROR
from randi.cli import main
from randi.domain.errors import ContractError
from randi.domain.fingerprints import (
    build_vault_fingerprints,
    matched_splits,
    normalize_text,
)
from randi.domain.models import Policy
from randi.domain.paths import MAX_TOKENS_PER_TEXT

KEY = HMAC_KEY.encode("utf-8")


def test_calibration_defaults_survive_cf_strip() -> None:
    report = run_calibration()
    cell = production_cell(report)
    assert report.chosen_shingle_size == 5
    assert report.chosen_min_hits == 1
    assert cell.confusion.fp == 0
    assert cell.confusion.tn == 64
    assert cell.confusion.tp == 96
    assert cell.confusion.fn == 0


@pytest.mark.parametrize("cf", CF_CHARS)
def test_zero_width_injection_is_caught(cf: str) -> None:
    fps = build_vault_fingerprints((("holdout", HOLDOUT_PLAINTEXT),), KEY)
    injected = cf.join(HOLDOUT_PLAINTEXT)
    assert matched_splits(fps, KEY, injected) == ("holdout",)


@pytest.mark.parametrize("mark", INVISIBLE_NON_CF)
def test_non_cf_invisible_injection_is_caught(mark: str) -> None:
    fps = build_vault_fingerprints((("holdout", HOLDOUT_PLAINTEXT),), KEY)
    injected = mark.join(HOLDOUT_PLAINTEXT)
    assert matched_splits(fps, KEY, injected) == ("holdout",)


def test_case_punctuation_and_nfkc_ligature_are_caught() -> None:
    fps = build_vault_fingerprints((("holdout", HOLDOUT_PLAINTEXT),), KEY)
    noisy = "ZXQV, HOLDOUT!!! ledger---nonce w7k2m9 pylor token"
    assert matched_splits(fps, KEY, noisy) == ("holdout",)
    source = "file secret token alpha bravo charlie"
    fps2 = build_vault_fingerprints((("holdout", source),), KEY, shingle_size=3)
    assert matched_splits(fps2, KEY, "ﬁle secret token alpha bravo charlie") == (
        "holdout",
    )


def test_partial_embed_and_boilerplate() -> None:
    fps = build_vault_fingerprints((("holdout", HOLDOUT_PLAINTEXT),), KEY)
    partial = "zxqv holdout ledger"
    assert matched_splits(fps, KEY, partial) == ()
    boiler = "========\n" + HOLDOUT_PLAINTEXT + "\n********"
    assert matched_splits(fps, KEY, boiler) == ("holdout",)


def test_homoglyph_boundary_cyrillic_a() -> None:
    latin = "alpha vault sample token nonce w7k2m9 pylor"
    cyrillic = latin.replace("a", "\u0430")
    assert normalize_text(latin) != normalize_text(cyrillic)
    fps = build_vault_fingerprints((("holdout", latin),), KEY)
    assert matched_splits(fps, KEY, cyrillic) == ()


def _write_pair(tmp_path: Path, n: int = 2) -> tuple[Path, Path]:
    rows = paired_cases(n, baseline_passed=False, candidate_passed=True)
    baseline = tmp_path / "baseline.jsonl"
    candidate = tmp_path / "candidate.jsonl"
    baseline.write_text(
        "\n".join(row.model_dump_json() for row in rows if row.variant == "baseline")
        + "\n",
        encoding="utf-8",
    )
    candidate.write_text(
        "\n".join(row.model_dump_json() for row in rows if row.variant == "candidate")
        + "\n",
        encoding="utf-8",
    )
    return baseline, candidate


def test_cli_error_paths_do_not_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("RANDI_HMAC_KEY", HMAC_KEY)
    # GitHub Actions injects GITHUB_EVENT_*; isolate so this audit stays fail-closed.
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    baseline, candidate = _write_pair(tmp_path)
    vault = write_vault(tmp_path / "vault.jsonl", 1, phrase=HOLDOUT_PHRASE)
    fps = tmp_path / "fps.json"
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {
                "action": "opened",
                "pull_request": {
                    "body": HOLDOUT_PLAINTEXT,
                    "head": {
                        "sha": "a" * 40,
                        "repo": {"full_name": "fork/randi"},
                    },
                    "base": {"repo": {"full_name": "org/randi"}},
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    phrases = tmp_path / "phrases.jsonl"
    phrases.write_text(
        json.dumps({"split": "holdout", "text": HOLDOUT_PLAINTEXT}) + "\n",
        encoding="utf-8",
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
    capsys.readouterr()
    commands: list[list[str]] = [
        [
            "compare",
            "--baseline",
            str(tmp_path / "missing.jsonl"),
            "--candidate",
            str(candidate),
        ],
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--config",
            str(tmp_path / "no.toml"),
        ],
        [
            "fingerprint",
            "--input",
            str(tmp_path / "missing.jsonl"),
            "--output",
            str(tmp_path / "out.json"),
        ],
        [
            "run",
            "--vault",
            str(tmp_path / "missing-vault.jsonl"),
            "--baseline",
            "python -c pass",
            "--candidate",
            "python -c pass",
        ],
        ["check-github-event", "--event-path", str(tmp_path / "missing-event.json")],
        [
            "check-github-event",
            "--event-path",
            str(event_path),
            "--event-name",
            "pull_request_target",
        ],
        ["github-exit", "--cli-exit", "-3"],
        [
            "mcp",
            "--budget-db",
            str(tmp_path / "b.sqlite"),
            "--mechanism",
            "thresholdout",
            "--max-budget",
            "1",
        ],
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--diff",
            str(tmp_path / "missing.diff"),
            "--fingerprints",
            str(fps),
        ],
    ]
    extra = (HOLDOUT_PHRASE, str(vault))
    for argv in commands:
        capsys.readouterr()
        code = main(argv)
        captured = capsys.readouterr()
        blob = captured.out + captured.err
        assert code == 2, argv
        assert_zero_leak(blob, extra=extra)


def test_jsonrpc_targeted_fuzz_parse_errors(tmp_path: Path) -> None:
    server = mcp_server(tmp_path)
    frames = [
        b"\x00\x01\x02not-json\n",
        b"\x80\xbf truncated utf8\n",
        ("[" * 2000 + "]" * 2000 + "\n").encode("ascii"),
        b'\xef\xbb\xbf{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
        b'{"jsonrpc":"2.0","id":1,"method":"ping"}\r\n',
        b'{"jsonrpc":"2.0","id":1,"id":2,"method":"ping"}\n',
        b'{"jsonrpc":"2.0","id":{"k":1},"method":"ping"}\n',
        b'{"jsonrpc":"2.0","id":[1],"method":"ping"}\n',
        b'[{"jsonrpc":"2.0","id":1,"method":"ping"}]\n',
        b'{"jsonrpc":"2.0","method":"tools/list"}\n',
        b'{"jsonrpc":"1.0","id":1,"method":"ping"}\n',
        b"null\n",
        b"42\n",
        b"true\n",
        b'"string"\n',
    ]
    stdin = BytesIO(
        b"".join(frames) + json.dumps(initialize_request()).encode() + b"\n"
    )
    stdout = BytesIO()
    server.serve(stdin, stdout)
    blob = stdout.getvalue().decode("utf-8", errors="replace")
    assert "Traceback" not in blob
    assert "RecursionError" not in blob
    for line in stdout.getvalue().splitlines():
        parsed = object_dict(json.loads(line.decode("utf-8")))
        assert parsed.get("jsonrpc") == "2.0"


@given(st.binary(min_size=1, max_size=80))
@settings(
    max_examples=40,
    suppress_health_check=(HealthCheck.function_scoped_fixture,),
)
def test_jsonrpc_random_bytes_never_crash(tmp_path: Path, raw: bytes) -> None:
    server = mcp_server(tmp_path)
    frame = raw if raw.endswith(b"\n") else raw + b"\n"
    stdout = BytesIO()
    server.serve(BytesIO(frame), stdout)
    blob = stdout.getvalue()
    assert b"Traceback" not in blob
    for line in blob.splitlines():
        object_dict(json.loads(line.decode("utf-8")))


def test_oversized_jsonl_toml_diff_and_tokens(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    huge_jsonl = write_oversize(tmp_path / "huge.jsonl")
    with pytest.raises(ContractError, match="size limit"):
        JsonlSource(huge_jsonl).load()
    huge_toml = write_oversize(tmp_path / "huge.toml")
    with pytest.raises(ContractError, match="size limit"):
        Policy.load(huge_toml)
    baseline, candidate = _write_pair(tmp_path)
    huge_diff = write_oversize(tmp_path / "huge.diff")
    code = main(
        [
            "compare",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--diff",
            str(huge_diff),
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.err
    too_many = "word " * (MAX_TOKENS_PER_TEXT + 2)
    with pytest.raises(ContractError, match="token"):
        build_vault_fingerprints((("holdout", too_many),), KEY)


def test_oversized_mcp_server_line(tmp_path: Path) -> None:
    from randi.adapters.mcp_stdio import MAX_JSONRPC_LINE_BYTES

    server = mcp_server(tmp_path)
    stdin = BytesIO(b"{" + b"a" * (MAX_JSONRPC_LINE_BYTES + 8) + b"}\n")
    stdout = BytesIO()
    server.serve(stdin, stdout)
    response = object_dict(json.loads(stdout.getvalue().decode().splitlines()[0]))
    assert object_dict(response["error"])["code"] == PARSE_ERROR


def test_symlink_jsonl_and_oversize_target(tmp_path: Path) -> None:
    real = tmp_path / "real.jsonl"
    row = paired_cases(1, baseline_passed=True, candidate_passed=True)[0]
    real.write_text(row.model_dump_json() + "\n", encoding="utf-8")
    link = tmp_path / "link.jsonl"
    link.symlink_to(real)
    loaded = JsonlSource(link, variant="baseline").load()
    assert loaded[0].case_id == row.case_id
    huge = write_oversize(tmp_path / "huge.jsonl")
    huge_link = tmp_path / "huge-link.jsonl"
    huge_link.symlink_to(huge)
    with pytest.raises(ContractError, match="size limit"):
        JsonlSource(huge_link).load()
