"""Isolated `AppRunner` using `subprocess` with `shell=False` (ADR 0006, ADR 0007)."""

from __future__ import annotations

import contextlib
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO

from randi.adapters.env_scrub import build_scrubbed_env
from randi.domain.digests import sha256_hex, sha256_json
from randi.domain.errors import ContractError
from randi.ports import InvocationOutcome

_READ_CHUNK = 4096
_STDIN_CHUNK = 65536
_JOIN_GRACE_SECONDS = 1.0
_DEFAULT_TIMEOUT_SECONDS = 30.0
_DEFAULT_MAX_OUTPUT_BYTES = 1_048_576


class SubprocessAppRunner:
    def __init__(
        self,
        *,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        max_output_bytes: int = _DEFAULT_MAX_OUTPUT_BYTES,
        extra_allowlist: Sequence[str] = (),
        extra_env: Mapping[str, str] | None = None,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ContractError("timeout_seconds must be a positive finite number")
        if max_output_bytes < 1:
            raise ContractError("max_output_bytes must be >= 1")
        self._timeout_seconds = timeout_seconds
        self._max_output_bytes = max_output_bytes
        self._extra_allowlist = tuple(extra_allowlist)
        self._extra_env = dict(extra_env or {})
        self._env = build_scrubbed_env(
            extra_allowlist=self._extra_allowlist,
            extra_env=self._extra_env,
        )
        self._file_digest_cache: dict[tuple[str, int, int], str] = {}

    def invoke(self, argv: Sequence[str], stdin: bytes) -> InvocationOutcome:
        parts = _require_argv(argv)
        stdout_buf = bytearray()
        stderr_buf = bytearray()
        truncated = threading.Event()
        stop_stdin = threading.Event()
        stdout_done = threading.Event()
        stderr_done = threading.Event()
        started = time.perf_counter()
        deadline = started + self._timeout_seconds
        with tempfile.TemporaryDirectory(prefix="randi-run-") as tmp:
            try:
                proc: subprocess.Popen[bytes] = subprocess.Popen(
                    parts,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    shell=False,
                    env=self._env,
                    cwd=tmp,
                    start_new_session=True,
                    bufsize=0,
                )
            except OSError:
                return InvocationOutcome(
                    returncode=127,
                    timed_out=False,
                    truncated=False,
                    stdout=b"",
                    stderr=b"",
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
            assert proc.stdout is not None
            assert proc.stderr is not None

            def kill() -> None:
                truncated.set()
                stop_stdin.set()
                _kill_process_group(proc)

            stdout_thread = threading.Thread(
                target=_pump_until_done,
                args=(
                    proc.stdout,
                    stdout_buf,
                    self._max_output_bytes,
                    kill,
                    stdout_done,
                ),
                daemon=True,
            )
            stderr_thread = threading.Thread(
                target=_pump_until_done,
                args=(
                    proc.stderr,
                    stderr_buf,
                    self._max_output_bytes,
                    kill,
                    stderr_done,
                ),
                daemon=True,
            )
            stdin_thread = threading.Thread(
                target=_feed_stdin,
                args=(proc.stdin, stdin, stop_stdin),
                daemon=True,
            )
            stdout_thread.start()
            stderr_thread.start()
            stdin_thread.start()
            timed_out = False
            remaining = deadline - time.perf_counter()
            try:
                try:
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(parts, self._timeout_seconds)
                    proc.wait(timeout=remaining)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    stop_stdin.set()
                    _kill_process_group(proc)
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        proc.wait(timeout=_JOIN_GRACE_SECONDS)
                else:
                    stop_stdin.set()
                    _kill_process_group(proc)
                stdin_thread.join(timeout=_JOIN_GRACE_SECONDS)
                stdout_thread.join(timeout=_JOIN_GRACE_SECONDS)
                stderr_thread.join(timeout=_JOIN_GRACE_SECONDS)
                pumps_finished = stdout_done.is_set() and stderr_done.is_set()
                if not pumps_finished:
                    truncated.set()
                returncode = proc.returncode
                return InvocationOutcome(
                    returncode=returncode,
                    timed_out=timed_out,
                    truncated=truncated.is_set(),
                    stdout=bytes(stdout_buf),
                    stderr=bytes(stderr_buf),
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
            finally:
                stop_stdin.set()
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    if stream is None:
                        continue
                    with contextlib.suppress(OSError, ValueError):
                        stream.close()

    def runner_digest(self, argv: Sequence[str]) -> str:
        parts = _require_argv(argv)
        artifacts = [
            self._artifact_digest(part, resolve_on_path=(index == 0))
            for index, part in enumerate(parts)
        ]
        return sha256_json(
            {
                "argv": parts,
                "timeout_seconds": self._timeout_seconds,
                "max_output_bytes": self._max_output_bytes,
                "env": {name: self._env[name] for name in sorted(self._env)},
                "artifacts": artifacts,
            }
        )

    def _artifact_digest(self, part: str, *, resolve_on_path: bool) -> str:
        path = Path(part)
        try:
            if path.is_file():
                return self._hash_file(path)
            if resolve_on_path:
                found = shutil.which(part, path=self._env.get("PATH") or "")
                if found is not None:
                    resolved = Path(found)
                    if resolved.is_file():
                        return self._hash_file(resolved)
        except OSError:
            return ""
        return ""

    def _hash_file(self, path: Path) -> str:
        stat = path.stat()
        key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
        cached = self._file_digest_cache.get(key)
        if cached is not None:
            return cached
        digest = sha256_hex(path.read_bytes())
        self._file_digest_cache[key] = digest
        return digest


def _require_argv(argv: Sequence[str]) -> list[str]:
    if isinstance(argv, str):
        raise ContractError("command must be an argv list, not a shell string")
    parts = list(argv)
    if not parts:
        raise ContractError("command argv must be a non-empty list")
    for part in parts:
        if part == "" or "\x00" in part:
            raise ContractError("command argv entries must be non-empty strings")
    return parts


def _kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        if proc.pid:
            os.killpg(proc.pid, 9)
    except OSError:
        with contextlib.suppress(OSError):
            proc.kill()


def _feed_stdin(
    stream: IO[bytes] | None, payload: bytes, stop: threading.Event
) -> None:
    if stream is None:
        return
    try:
        offset = 0
        while offset < len(payload):
            if stop.is_set():
                return
            try:
                written = os.write(
                    stream.fileno(), payload[offset : offset + _STDIN_CHUNK]
                )
            except OSError:
                return
            if written <= 0:
                return
            offset += written
    finally:
        with contextlib.suppress(OSError):
            stream.close()


def _pump_until_done(
    stream: IO[bytes],
    bucket: bytearray,
    limit: int,
    kill: Callable[[], None],
    done: threading.Event,
) -> None:
    try:
        _pump(stream, bucket, limit, kill)
    finally:
        done.set()


def _pump(
    stream: IO[bytes],
    bucket: bytearray,
    limit: int,
    kill: Callable[[], None],
) -> None:
    try:
        fd = stream.fileno()
    except OSError:
        return
    try:
        while True:
            try:
                chunk = os.read(fd, _READ_CHUNK)
            except OSError:
                return
            if not chunk:
                return
            remaining = limit - len(bucket)
            if remaining <= 0:
                kill()
                return
            if len(chunk) > remaining:
                bucket.extend(chunk[:remaining])
                kill()
                return
            bucket.extend(chunk)
    except OSError:
        return
