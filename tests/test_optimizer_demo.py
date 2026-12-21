"""End-to-end optimizer consumer demo (FR-20). Token-free, zero-leak."""

from __future__ import annotations

import ast
import contextlib
import gc
import json
import os
import subprocess
import sys
import threading
import warnings
from pathlib import Path
from typing import IO, cast

import pytest
from examples.optimizer_demo.build_demo import HOLDOUT_PHRASE
from examples.optimizer_demo.mcp_client import (
    MAX_MCP_FRAME_BYTES,
    McpClientError,
    StdioMcpClient,
)
from examples.optimizer_demo.run_demo import main, run_trajectory, start_mcp

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "optimizer_demo"
UNTRUSTED = ("search.py", "mcp_client.py", "extract.py")


def test_runtime_does_not_depend_on_optimizer_libraries() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for name in ("dspy", "gepa", "langgraph"):
        assert name not in text


def test_demo_files_exist() -> None:
    for name in (
        "visible.jsonl",
        "holdout_vault.jsonl",
        "baseline.jsonl",
        "candidate_generalize.jsonl",
        "candidate_overfit.jsonl",
        "gate.toml",
        "configs/baseline.json",
        "configs/generalize.json",
        "configs/overfit.json",
        "run_demo.py",
        "search.py",
        "extract.py",
        "README.md",
    ):
        assert (DEMO / name).is_file(), name


def test_untrusted_optimizer_modules_do_not_reference_the_vault() -> None:
    for name in UNTRUSTED:
        text = (DEMO / name).read_text(encoding="utf-8")
        assert "holdout_vault" not in text
        assert HOLDOUT_PHRASE not in text
        assert "m6k4r2" not in text
        assert "hold-31" not in text


def test_untrusted_subprocess_calls_use_shell_false() -> None:
    for name in ("mcp_client.py", "run_demo.py"):
        tree = ast.parse((DEMO / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            attr = func.attr if isinstance(func, ast.Attribute) else ""
            if attr not in {"Popen", "run"}:
                continue
            keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
            assert "shell" in keywords, f"{name} subprocess call missing shell="
            shell = keywords["shell"]
            assert isinstance(shell, ast.Constant) and shell.value is False


def test_generalizing_trajectory_is_approved(tmp_path: Path) -> None:
    result = run_trajectory("generalize", tmp=tmp_path, max_budget=2)
    gate = cast(dict[str, object], result["gate"])
    assert result["selected"] == "generalize"
    assert result["visible_score"] == 1.0
    assert result["budget_exhausted"] is False
    assert result["budget_remaining"] == 2
    assert gate["decision"] == "APPROVE"
    assert gate["exit_code"] == 0
    blob = str(result)
    assert HOLDOUT_PHRASE not in blob
    assert "holdout_vault" not in blob
    assert "m6k4r2" not in blob


def test_overfit_trajectory_exhausts_budget_and_is_blocked(tmp_path: Path) -> None:
    result = run_trajectory("overfit", tmp=tmp_path, max_budget=2, hammer_queries=4)
    gate = cast(dict[str, object], result["gate"])
    assert result["selected"] == "overfit"
    assert result["visible_score"] == 1.0
    assert result["budget_exhausted"] is True
    assert result["budget_remaining"] == 0
    assert gate["decision"] == "BLOCK"
    assert gate["exit_code"] == 20
    reasons_obj = gate["reasons"]
    warnings_obj = gate["warnings"]
    assert isinstance(reasons_obj, list)
    assert isinstance(warnings_obj, list)
    reasons = cast(list[object], reasons_obj)
    warnings = cast(list[object], warnings_obj)
    assert "PROTECTED_REGRESSION" in reasons
    assert "GOODHART_DIVERGENCE" in warnings
    traces_obj = result["mcp_traces"]
    assert isinstance(traces_obj, list)
    traces = cast(list[object], traces_obj)
    exhausted = False
    for item in traces:
        if (
            isinstance(item, dict)
            and cast(dict[str, object], item).get("exhausted") is True
        ):
            exhausted = True
    assert exhausted is True
    blob = str(result)
    assert HOLDOUT_PHRASE not in blob
    assert "m6k4r2" not in blob


def test_relative_tmp_from_outside_working_directory(tmp_path: Path) -> None:
    outside = tmp_path / "work"
    outside.mkdir()
    completed = subprocess.run(
        [
            sys.executable,
            str(DEMO / "run_demo.py"),
            "--trajectory",
            "generalize",
            "--tmp",
            "rel-tmp",
        ],
        cwd=outside,
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    gate = cast(dict[str, object], payload["gate"])
    assert gate["decision"] == "APPROVE"
    assert (outside / "rel-tmp" / "generalize-candidate.jsonl").is_file()
    assert HOLDOUT_PHRASE not in completed.stdout


def test_run_trajectory_closes_mcp_stdio_pipes(tmp_path: Path) -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        run_trajectory("generalize", tmp=tmp_path, max_budget=2)
        gc.collect()
    leftover = [
        warning
        for warning in caught
        if issubclass(warning.category, ResourceWarning)
        and "unclosed file" in str(warning.message)
    ]
    assert leftover == []


def test_run_trajectory_kills_mcp_if_client_init_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: object, **_kwargs: object) -> StdioMcpClient:
        raise RuntimeError("no client")

    monkeypatch.setattr("examples.optimizer_demo.run_demo.StdioMcpClient", boom)
    with pytest.raises(RuntimeError, match="no client"):
        run_trajectory("generalize", tmp=tmp_path, max_budget=2)
    stderr_path = tmp_path / "generalize-mcp.stderr"
    assert stderr_path.is_file()


def test_start_mcp_does_not_pipe_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    def fake_popen(*_args: object, **kwargs: object) -> object:
        captured.update(kwargs)
        raise RuntimeError("stop")

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    with pytest.raises(RuntimeError, match="stop"):
        start_mcp(
            budget_db=tmp_path / "budget.sqlite",
            holdout_score=1.0,
            max_budget=1,
        )
    assert captured["stderr"] is not subprocess.PIPE
    assert captured["stderr"] is subprocess.DEVNULL
    assert captured["shell"] is False


def test_start_mcp_rejects_piped_stderr(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="PIPE"):
        start_mcp(
            budget_db=tmp_path / "budget.sqlite",
            holdout_score=1.0,
            max_budget=1,
            stderr=subprocess.PIPE,  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="STDOUT"):
        start_mcp(
            budget_db=tmp_path / "budget.sqlite",
            holdout_score=1.0,
            max_budget=1,
            stderr=subprocess.STDOUT,  # type: ignore[arg-type]
        )


def test_mcp_client_times_out_on_hung_server() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        shell=False,
    )
    client = StdioMcpClient(proc, timeout_seconds=0.2)
    try:
        with pytest.raises(McpClientError, match="timeout"):
            client.initialize()
    finally:
        client.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_corrupt_budget_db_exits_with_structured_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "generalize-budget.sqlite").write_bytes(b"not a sqlite database")
    code = main(["--trajectory", "generalize", "--tmp", str(tmp_path)])
    captured = capsys.readouterr()
    assert code == 2
    payload = json.loads(captured.out)
    assert payload == {"error": "mcp client failed"}
    assert HOLDOUT_PHRASE not in captured.out
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out


def test_mcp_client_rejects_oversized_single_chunk_frame() -> None:
    payload = b"x" * 64
    client, stdin, stdout = _client_with_stdout(payload, max_line_bytes=16)
    try:
        with pytest.raises(McpClientError, match="frame") as exc_info:
            _read_one_frame(client)
        message = str(exc_info.value)
        assert payload.decode("ascii") not in message
        assert "xxxx" not in message
        assert "Traceback" not in message
    finally:
        stdin.close()
        stdout.close()


def test_mcp_client_rejects_oversized_multi_chunk_frame_without_newline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("examples.optimizer_demo.mcp_client._READ_CHUNK", 8)
    payload = b"y" * 24
    client, stdin, stdout = _client_with_stdout(payload, max_line_bytes=12)
    try:
        with pytest.raises(McpClientError, match="frame") as exc_info:
            _read_one_frame(client)
        message = str(exc_info.value)
        assert payload.decode("ascii") not in message
        assert "yyyy" not in message
    finally:
        stdin.close()
        stdout.close()


def test_mcp_client_wraps_broken_pipe_on_stdin_write() -> None:
    proc = cast(
        subprocess.Popen[bytes],
        _DummyProc(stdin=_BrokenWriteStdin(), stdout=_DummyStdout()),
    )
    client = StdioMcpClient(proc)
    with pytest.raises(McpClientError, match="stdin") as exc_info:
        client.initialize()
    assert not isinstance(exc_info.value, BrokenPipeError)
    assert "Traceback" not in str(exc_info.value)


def test_mcp_client_wraps_broken_pipe_on_stdin_flush() -> None:
    proc = cast(
        subprocess.Popen[bytes],
        _DummyProc(stdin=_BrokenFlushStdin(), stdout=_DummyStdout()),
    )
    client = StdioMcpClient(proc)
    with pytest.raises(McpClientError, match="stdin") as exc_info:
        client.initialize()
    assert not isinstance(exc_info.value, BrokenPipeError)


def test_mcp_client_close_wraps_timeout_after_kill() -> None:
    proc = _HangAfterKillProc()
    client = StdioMcpClient(cast(subprocess.Popen[bytes], proc))
    with pytest.raises(McpClientError, match="did not exit") as exc_info:
        client.close()
    assert proc.killed is True
    assert proc.wait_calls == 2
    assert not isinstance(exc_info.value, subprocess.TimeoutExpired)
    assert "Traceback" not in str(exc_info.value)


def test_mcp_client_read_wraps_select_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> list[int]:
        raise OSError("EBADF")

    monkeypatch.setattr("examples.optimizer_demo.mcp_client.select.select", boom)
    client, stdin, stdout = _client_with_stdout(b"no-newline-yet", max_line_bytes=1024)
    try:
        with pytest.raises(McpClientError, match="read failed") as exc_info:
            _read_one_frame(client)
        assert not isinstance(exc_info.value, OSError)
        assert "Traceback" not in str(exc_info.value)
    finally:
        stdin.close()
        stdout.close()


def test_mcp_client_read_wraps_os_read_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> bytes:
        raise OSError("EIO")

    monkeypatch.setattr("examples.optimizer_demo.mcp_client.os.read", boom)
    client, stdin, stdout = _client_with_stdout(b"partial", max_line_bytes=1024)
    try:
        with pytest.raises(McpClientError, match="read failed") as exc_info:
            _read_one_frame(client)
        assert not isinstance(exc_info.value, OSError)
    finally:
        stdin.close()
        stdout.close()


def test_mcp_client_json_loads_recursion_is_content_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("examples.optimizer_demo.mcp_client.json.loads", boom)
    payload = b'{"jsonrpc":"2.0","id":1,"result":{}}\n'
    stdin_r, stdin_w = os.pipe()
    stdout_r, stdout_w = os.pipe()
    written = os.write(stdout_w, payload)
    assert written == len(payload)
    os.close(stdout_w)
    stdin = os.fdopen(stdin_w, "wb", buffering=0)
    stdout = os.fdopen(stdout_r, "rb", buffering=0)
    proc = cast(subprocess.Popen[bytes], _DummyProc(stdin=stdin, stdout=stdout))
    client = StdioMcpClient(proc, timeout_seconds=1.0, max_line_bytes=1024)
    try:
        with pytest.raises(McpClientError, match="json-rpc") as exc_info:
            client.initialize()
        message = str(exc_info.value)
        assert "RecursionError" not in message
        assert "too deep" not in message
        assert "Traceback" not in message
    finally:
        stdin.close()
        stdout.close()
        os.close(stdin_r)


def test_mcp_client_rejects_missing_pipes_and_invalid_limits() -> None:
    with pytest.raises(McpClientError, match="pipes"):
        StdioMcpClient(
            cast(subprocess.Popen[bytes], _DummyProc(stdin=None, stdout=_DummyStdout()))
        )
    proc = cast(
        subprocess.Popen[bytes],
        _DummyProc(stdin=_BrokenCloseStdin(), stdout=_DummyStdout()),
    )
    with pytest.raises(McpClientError, match="timeout"):
        StdioMcpClient(proc, timeout_seconds=float("nan"))
    with pytest.raises(McpClientError, match="max frame"):
        StdioMcpClient(proc, max_line_bytes=0)


def test_mcp_client_tool_result_errors_are_content_free() -> None:
    proc = cast(
        subprocess.Popen[bytes],
        _DummyProc(stdin=_BrokenCloseStdin(), stdout=_DummyStdout()),
    )
    client = StdioMcpClient(proc)

    def request_with(payload: dict[str, object]) -> object:
        def _fake(_method: str, _params: object = None) -> dict[str, object]:
            return payload

        return _fake

    client._request = request_with({"content": []})  # type: ignore[method-assign]
    with pytest.raises(McpClientError, match="invalid tool"):
        client.budget_status()
    client._request = request_with({"content": ["nope"]})  # type: ignore[method-assign]
    with pytest.raises(McpClientError, match="invalid tool"):
        client.budget_status()
    client._request = request_with({"content": [{"text": 1}]})  # type: ignore[method-assign]
    with pytest.raises(McpClientError, match="invalid tool"):
        client.budget_status()
    client._request = request_with(  # type: ignore[method-assign]
        {"content": [{"text": "budget exceeded"}], "isError": True}
    )
    assert client.budget_status() == {
        "isError": True,
        "message": "budget exceeded",
    }
    client._request = request_with({"content": [{"text": "not-json"}]})  # type: ignore[method-assign]
    with pytest.raises(McpClientError, match="invalid tool"):
        client.budget_status()
    client._request = request_with({"content": [{"text": "[1]"}]})  # type: ignore[method-assign]
    with pytest.raises(McpClientError, match="invalid tool"):
        client.budget_status()


def test_mcp_client_rpc_error_and_non_object_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run(payload: bytes, matcher: str) -> None:
        stdin_r, stdin_w = os.pipe()
        stdout_r, stdout_w = os.pipe()
        written = os.write(stdout_w, payload)
        assert written == len(payload)
        os.close(stdout_w)
        stdin = os.fdopen(stdin_w, "wb", buffering=0)
        stdout = os.fdopen(stdout_r, "rb", buffering=0)
        proc = cast(subprocess.Popen[bytes], _DummyProc(stdin=stdin, stdout=stdout))
        client = StdioMcpClient(proc, timeout_seconds=1.0, max_line_bytes=1024)
        try:
            with pytest.raises(McpClientError, match=matcher):
                client.initialize()
        finally:
            stdin.close()
            stdout.close()
            os.close(stdin_r)

    run(b'{"jsonrpc":"2.0","id":1,"error":{"code":-1}}\n', "json-rpc error")
    run(b'{"jsonrpc":"2.0","id":1,"result":[]}\n', "invalid json-rpc result")
    run(b"[1]\n", "invalid json-rpc")


def test_mcp_client_close_handles_broken_pipe() -> None:
    proc = _DummyProc(stdin=_BrokenCloseStdin(), stdout=_BrokenCloseStdout())
    client = StdioMcpClient(cast(subprocess.Popen[bytes], proc))
    client.close()
    assert proc.wait_calls == 1


def test_mcp_client_rejects_oversized_frame_with_newline() -> None:
    payload = b"x" * 32 + b"\n"
    client, stdin, stdout = _client_with_stdout(payload, max_line_bytes=8)
    try:
        with pytest.raises(McpClientError, match="frame"):
            _read_one_frame(client)
    finally:
        stdin.close()
        stdout.close()


def test_mcp_read_line_crlf_split_across_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chunks = [b'{"jsonrpc":"2.0","id":1,"result":{}}\r', b"\n"]

    def fake_read(_fd: int, _n: int) -> bytes:
        if not chunks:
            return b""
        return chunks.pop(0)

    def fake_select(
        rlist: list[int],
        _w: list[int],
        _x: list[int],
        _t: float | None,
    ) -> tuple[list[int], list[int], list[int]]:
        return (rlist, [], [])

    monkeypatch.setattr("examples.optimizer_demo.mcp_client.os.read", fake_read)
    monkeypatch.setattr(
        "examples.optimizer_demo.mcp_client.select.select",
        fake_select,
    )
    client, stdin, stdout = _client_with_stdout(b"", max_line_bytes=1024)
    try:
        line = _read_one_frame(client)
        assert line == b'{"jsonrpc":"2.0","id":1,"result":{}}'
        assert b"\r" not in line
        assert b"\n" not in line
    finally:
        stdin.close()
        stdout.close()


def test_mcp_read_line_preserves_leftover_bytes_from_multi_frame_chunk() -> None:
    first = b'{"jsonrpc":"2.0","id":1,"result":{"n":1}}'
    second = b'{"jsonrpc":"2.0","id":2,"result":{"n":2}}'
    payload = first + b"\n" + second + b"\n"
    client, stdin, stdout = _client_with_stdout(payload, max_line_bytes=1024)
    try:
        assert _read_one_frame(client) == first
        assert client._buf.startswith(second)  # type: ignore[reportPrivateUsage]
        assert _read_one_frame(client) == second
        assert client._buf == b""  # type: ignore[reportPrivateUsage]
    finally:
        stdin.close()
        stdout.close()


def test_mcp_read_line_accepts_exact_cap_and_rejects_cap_plus_one() -> None:
    cap = 64
    exact = b"x" * cap + b"\n"
    client, stdin, stdout = _client_with_stdout(exact, max_line_bytes=cap)
    try:
        assert _read_one_frame(client) == b"x" * cap
    finally:
        stdin.close()
        stdout.close()
    too_big = b"y" * (cap + 1) + b"\n"
    client, stdin, stdout = _client_with_stdout(too_big, max_line_bytes=cap)
    try:
        with pytest.raises(McpClientError, match="frame") as exc_info:
            _read_one_frame(client)
        message = str(exc_info.value)
        assert "yyyy" not in message
        assert too_big.decode("ascii") not in message
        assert "Traceback" not in message
    finally:
        stdin.close()
        stdout.close()


def test_mcp_read_line_accepts_one_mib_frame_at_production_cap() -> None:
    cap = 1024 * 1024
    assert cap == MAX_MCP_FRAME_BYTES
    payload = b"x" * cap + b"\n"
    client, stdin, stdout = _client_with_prefilled_frame(payload, max_line_bytes=cap)
    try:
        assert _read_one_frame(client) == b"x" * cap
    finally:
        stdin.close()
        stdout.close()


def test_mcp_read_line_rejects_one_mib_plus_one_content_free() -> None:
    cap = 1024 * 1024
    sentinel = b"SEALED_HOLDOUT_MCP_FRAME"
    payload = sentinel + b"y" * (cap + 1 - len(sentinel)) + b"\n"
    client, stdin, stdout = _client_with_prefilled_frame(payload, max_line_bytes=cap)
    try:
        with pytest.raises(McpClientError, match="frame") as exc_info:
            _read_one_frame(client)
        message = str(exc_info.value)
        assert "SEALED_HOLDOUT_MCP_FRAME" not in message
        assert "yyyy" not in message
        assert "Traceback" not in message
    finally:
        stdin.close()
        stdout.close()


def test_mcp_read_line_accepts_crlf_at_one_mib_cap_boundary() -> None:
    cap = 1024 * 1024
    payload = b"z" * (cap - 1) + b"\r\n"
    client, stdin, stdout = _client_with_prefilled_frame(payload, max_line_bytes=cap)
    try:
        line = _read_one_frame(client)
        assert line == b"z" * (cap - 1)
        assert b"\r" not in line
        assert b"\n" not in line
    finally:
        stdin.close()
        stdout.close()


def test_mcp_read_line_rejects_one_mib_plus_one_streamed_over_pipe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cap = 1024 * 1024
    assert cap == MAX_MCP_FRAME_BYTES
    reads = {"n": 0}
    real_read = os.read

    def counting_read(fd: int, n: int) -> bytes:
        reads["n"] += 1
        return real_read(fd, n)

    monkeypatch.setattr("examples.optimizer_demo.mcp_client.os.read", counting_read)
    sentinel = b"SEALED_HOLDOUT_MCP_STREAM"
    payload = sentinel + b"x" * (cap + 1 - len(sentinel)) + b"\n"
    stdin_r, stdin_w = os.pipe()
    stdout_r, stdout_w = os.pipe()
    os.close(stdin_r)

    def writer() -> None:
        view = memoryview(payload)
        offset = 0
        chunk = 64 * 1024
        try:
            while offset < len(payload):
                try:
                    n = os.write(stdout_w, view[offset : offset + chunk])
                except BrokenPipeError:
                    return
                if n == 0:
                    return
                offset += n
        finally:
            with contextlib.suppress(OSError):
                os.close(stdout_w)

    thread = threading.Thread(target=writer)
    thread.start()
    stdin = os.fdopen(stdin_w, "wb", buffering=0)
    stdout = os.fdopen(stdout_r, "rb", buffering=0)
    proc = cast(subprocess.Popen[bytes], _DummyProc(stdin=stdin, stdout=stdout))
    client = StdioMcpClient(proc, timeout_seconds=5.0, max_line_bytes=cap)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        try:
            with pytest.raises(McpClientError, match="frame") as exc_info:
                _read_one_frame(client)
            message = str(exc_info.value)
            assert "SEALED_HOLDOUT_MCP_STREAM" not in message
            assert "xxxx" not in message
            assert "Traceback" not in message
        finally:
            stdin.close()
            stdout.close()
            thread.join(timeout=5)
            gc.collect()
        leftover = [
            warning
            for warning in caught
            if issubclass(warning.category, ResourceWarning)
            and "unclosed file" in str(warning.message)
        ]
        assert leftover == []
    assert not thread.is_alive()
    assert reads["n"] > 1


def test_mcp_read_line_rejects_crlf_past_one_mib_cap_boundary() -> None:
    cap = 1024 * 1024
    payload = b"z" * cap + b"\r\n"
    assert payload[cap : cap + 2] == b"\r\n"
    client, stdin, stdout = _client_with_prefilled_frame(payload, max_line_bytes=cap)
    try:
        with pytest.raises(McpClientError, match="frame") as exc_info:
            _read_one_frame(client)
        message = str(exc_info.value)
        assert "zzzz" not in message
        assert "Traceback" not in message
    finally:
        stdin.close()
        stdout.close()


def test_mcp_client_close_timeout_then_wait_oserror() -> None:
    proc = _TimeoutThenOsErrorProc()
    client = StdioMcpClient(cast(subprocess.Popen[bytes], proc))
    client.close()
    assert proc.killed is True
    assert proc.wait_calls == 2


def test_mcp_client_close_swallows_wait_oserror() -> None:
    proc = _WaitOsErrorProc()
    client = StdioMcpClient(cast(subprocess.Popen[bytes], proc))
    client.close()
    assert proc.wait_calls == 1


def test_mcp_client_context_manager_close_does_not_leak_broken_pipe() -> None:
    proc = _DummyProc(stdin=_BrokenCloseStdin(), stdout=_DummyStdout())
    with StdioMcpClient(cast(subprocess.Popen[bytes], proc)):
        pass
    assert proc.wait_calls == 1


class _HangAfterKillProc:
    def __init__(self) -> None:
        self.stdin = _BrokenCloseStdin()
        self.stdout = _DummyStdout()
        self.wait_calls = 0
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        self.wait_calls += 1
        raise subprocess.TimeoutExpired(cmd="randi-mcp", timeout=5)

    def kill(self) -> None:
        self.killed = True

    def poll(self) -> int | None:
        return None


class _DummyProc:
    def __init__(self, *, stdin: object, stdout: object) -> None:
        self.stdin = stdin
        self.stdout = stdout
        self.wait_calls = 0

    def wait(self, timeout: float | None = None) -> int:
        self.wait_calls += 1
        return 0

    def kill(self) -> None:
        return None

    def poll(self) -> int | None:
        return 0


class _DummyStdout:
    def fileno(self) -> int:
        return -1

    def close(self) -> None:
        return None


class _BrokenCloseStdout:
    def fileno(self) -> int:
        return -1

    def close(self) -> None:
        raise BrokenPipeError


class _TimeoutThenOsErrorProc:
    def __init__(self) -> None:
        self.stdin = _BrokenCloseStdin()
        self.stdout = _DummyStdout()
        self.wait_calls = 0
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        self.wait_calls += 1
        if self.wait_calls == 1:
            raise subprocess.TimeoutExpired(cmd="randi-mcp", timeout=5)
        raise OSError("ECHILD")

    def kill(self) -> None:
        self.killed = True

    def poll(self) -> int | None:
        return None


class _WaitOsErrorProc:
    def __init__(self) -> None:
        self.stdin = _BrokenCloseStdin()
        self.stdout = _DummyStdout()
        self.wait_calls = 0

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        self.wait_calls += 1
        raise OSError("ECHILD")

    def kill(self) -> None:
        return None

    def poll(self) -> int | None:
        return 0


class _BrokenWriteStdin:
    def write(self, _data: bytes) -> int:
        raise BrokenPipeError

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None


class _BrokenFlushStdin:
    def write(self, data: bytes) -> int:
        return len(data)

    def flush(self) -> None:
        raise BrokenPipeError

    def close(self) -> None:
        return None


class _BrokenCloseStdin:
    def write(self, data: bytes) -> int:
        return len(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        raise BrokenPipeError


def _client_with_stdout(
    payload: bytes, *, max_line_bytes: int
) -> tuple[StdioMcpClient, IO[bytes], IO[bytes]]:
    stdin_r, stdin_w = os.pipe()
    stdout_r, stdout_w = os.pipe()
    written = os.write(stdout_w, payload)
    assert written == len(payload)
    os.close(stdout_w)
    os.close(stdin_r)
    stdin = os.fdopen(stdin_w, "wb", buffering=0)
    stdout = os.fdopen(stdout_r, "rb", buffering=0)
    proc = cast(subprocess.Popen[bytes], _DummyProc(stdin=stdin, stdout=stdout))
    client = StdioMcpClient(proc, timeout_seconds=1.0, max_line_bytes=max_line_bytes)
    return client, stdin, stdout


def _client_with_prefilled_frame(
    payload: bytes, *, max_line_bytes: int
) -> tuple[StdioMcpClient, IO[bytes], IO[bytes]]:
    """Load a frame into `_buf` so 1 MiB cases are not limited by pipe capacity."""
    client, stdin, stdout = _client_with_stdout(b"", max_line_bytes=max_line_bytes)
    client._buf.extend(payload)  # type: ignore[reportPrivateUsage]
    return client, stdin, stdout


def _read_one_frame(client: StdioMcpClient) -> bytes:
    return client._read_line()  # type: ignore[reportPrivateUsage]
