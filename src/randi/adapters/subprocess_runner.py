"""Isolated `AppRunner` using `subprocess` with `shell=False` (ADR 0006, ADR 0007)."""

from __future__ import annotations

import contextlib
import os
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
        if timeout_seconds <= 0:
            raise ContractError("timeout_seconds must be positive")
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
        started = time.perf_counter()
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
                _kill_process_group(proc)

            stdout_thread = threading.Thread(
                target=_pump,
                args=(proc.stdout, stdout_buf, self._max_output_bytes, kill),
                daemon=True,
            )
            stderr_thread = threading.Thread(
                target=_pump,
                args=(proc.stderr, stderr_buf, self._max_output_bytes, kill),
                daemon=True,
            )
            stdout_thread.start()
            stderr_thread.start()
            timed_out = False
            try:
                if proc.stdin is not None:
                    with contextlib.suppress(OSError):
                        proc.stdin.write(stdin)
                    with contextlib.suppress(OSError):
                        proc.stdin.close()
                proc.wait(timeout=self._timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_process_group(proc)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=1)
            stdout_thread.join(timeout=1)
            stderr_thread.join(timeout=1)
            returncode = proc.returncode
            return InvocationOutcome(
                returncode=returncode,
                timed_out=timed_out,
                truncated=truncated.is_set(),
                stdout=bytes(stdout_buf),
                stderr=bytes(stderr_buf),
                latency_ms=(time.perf_counter() - started) * 1000,
            )

    def runner_digest(self, argv: Sequence[str]) -> str:
        parts = _require_argv(argv)
        artifacts = [self._file_digest(part) for part in parts]
        return sha256_json(
            {
                "argv": parts,
                "timeout_seconds": self._timeout_seconds,
                "max_output_bytes": self._max_output_bytes,
                "env_allowlist": sorted({*self._extra_allowlist}),
                "extra_env": {
                    name: self._extra_env[name] for name in sorted(self._extra_env)
                },
                "artifacts": artifacts,
            }
        )

    def _file_digest(self, part: str) -> str:
        path = Path(part)
        try:
            if not path.is_file():
                return ""
            stat = path.stat()
            key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
            cached = self._file_digest_cache.get(key)
            if cached is not None:
                return cached
            digest = sha256_hex(path.read_bytes())
            self._file_digest_cache[key] = digest
            return digest
        except OSError:
            return ""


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


def _pump(
    stream: IO[bytes],
    bucket: bytearray,
    limit: int,
    kill: Callable[[], None],
) -> None:
    try:
        while True:
            chunk = stream.read(_READ_CHUNK)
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
