"""CLI wiring for `randi mcp`."""

from __future__ import annotations

import json
from argparse import Namespace
from io import BytesIO
from pathlib import Path

import pytest
from tests.helpers import case_result
from tests.mcp_support import (
    exchange_mcp,
    initialize_request,
    object_dict,
    object_list,
    tool_call,
    tool_payload,
)

from randi.cli import main
from randi.cli.mcp import build_mcp_server


class _Stdio:
    def __init__(self, buf: BytesIO) -> None:
        self.buffer = buf


def test_mcp_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["mcp", "--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert "aggregate" in out.lower()
    assert "--budget-db" in out
    assert "--mechanism" in out
    assert "default" in out.lower()
    assert "csprng" in out
    assert "--transport" in out
    assert "stdio" in out
    assert "http" in out
    assert "--host" in out
    assert "--port" in out
    assert "--allowed-origin" in out


def test_mcp_requires_holdout_binding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "mcp",
            "--budget-db",
            str(tmp_path / "b.sqlite"),
            "--mechanism",
            "thresholdout",
            "--max-budget",
            "1",
        ]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "holdout-score" in err
    assert "UNIQUE_HOLDOUT" not in err


def test_mcp_startup_oserror_does_not_leak_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "/secret/holdout-vault.jsonl"

    def boom(_args: object) -> None:
        raise OSError(2, "No such file or directory", secret)

    monkeypatch.setattr("randi.cli.mcp.build_mcp_server", boom)
    code = main(
        [
            "mcp",
            "--budget-db",
            str(tmp_path / "b.sqlite"),
            "--mechanism",
            "thresholdout",
            "--max-budget",
            "1",
            "--holdout-score",
            "0.5",
        ]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert secret not in err
    assert "holdout-vault" not in err
    assert "error:" in err


def test_mcp_unexpected_startup_error_does_not_leak_relative_filename(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """P9: slash-free names and unexpected exception types stay off stderr."""
    leaked = "holdout-vault.jsonl"

    def boom(_args: object) -> None:
        raise RuntimeError(f"failed to open {leaked}")

    monkeypatch.setattr("randi.cli.mcp.build_mcp_server", boom)
    code = main(
        [
            "mcp",
            "--budget-db",
            str(tmp_path / "b.sqlite"),
            "--mechanism",
            "thresholdout",
            "--max-budget",
            "1",
            "--holdout-score",
            "0.5",
        ]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert leaked not in err
    assert "RuntimeError" not in err
    assert "failed to open" not in err
    assert "error: internal error" in err


def test_mcp_stdio_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[dict[str, object]] = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}},
        },
        tool_call(2, "budget_status"),
    ]
    payload = "".join(json.dumps(item) + "\n" for item in requests)
    stdin_buf = BytesIO(payload.encode("utf-8"))
    stdout_buf = BytesIO()
    monkeypatch.setattr("sys.stdin", _Stdio(stdin_buf))
    monkeypatch.setattr("sys.stdout", _Stdio(stdout_buf))
    code = main(
        [
            "mcp",
            "--budget-db",
            str(tmp_path / "b.sqlite"),
            "--mechanism",
            "thresholdout",
            "--max-budget",
            "4",
            "--holdout-score",
            "0.5",
            "--threshold",
            "0.05",
            "--sigma",
            "0",
            "--rng",
            "seeded",
            "--seed",
            "42",
        ]
    )
    assert code == 0
    messages = [
        object_dict(json.loads(line))
        for line in stdout_buf.getvalue().decode("utf-8").splitlines()
    ]
    server_info = object_dict(object_dict(messages[0]["result"])["serverInfo"])
    assert server_info["name"] == "randi"
    content = object_list(object_dict(messages[1]["result"])["content"])
    status = object_dict(json.loads(str(object_dict(content[0])["text"])))
    assert status["budget_remaining"] == 4


def test_mcp_http_rejects_non_loopback_host(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "mcp",
            "--transport",
            "http",
            "--host",
            "0.0.0.0",
            "--budget-db",
            str(tmp_path / "b.sqlite"),
            "--mechanism",
            "thresholdout",
            "--max-budget",
            "1",
            "--holdout-score",
            "0.5",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "loopback" in captured.err
    assert "Traceback" not in captured.err
    assert "0.0.0.0" not in captured.out


def test_mcp_holdout_results_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "holdout.jsonl"
    rows = [
        case_result(case_id="h-0", split="holdout", variant="candidate", passed=True),
        case_result(case_id="h-1", split="holdout", variant="candidate", passed=False),
        case_result(case_id="h-0", split="holdout", variant="baseline", passed=False),
        case_result(case_id="h-1", split="holdout", variant="baseline", passed=False),
    ]
    path.write_text(
        "\n".join(row.model_dump_json() for row in rows) + "\n",
        encoding="utf-8",
    )
    args = Namespace(
        budget_db=str(tmp_path / "b.sqlite"),
        mechanism="thresholdout",
        max_budget=2,
        threshold=0.05,
        sigma=0.0,
        noise="laplace",
        eta=None,
        rng="seeded",
        seed=42,
        holdout_score=None,
        holdout_results=str(path),
        config=None,
        vault=None,
    )
    server = build_mcp_server(args)
    responses = exchange_mcp(
        server,
        [
            initialize_request(),
            tool_call(2, "adaptive_query", {"visible_score": 0.5}),
        ],
    )
    payload = tool_payload(responses[1])
    assert payload["kind"] == "visible"
    assert payload["released_score"] == 0.5
    blob = json.dumps(responses)
    assert "h-0" not in blob
    assert "h-1" not in blob
