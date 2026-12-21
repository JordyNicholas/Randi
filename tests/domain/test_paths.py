"""Filesystem path guards and bounded reads (TOCTOU / special files)."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from io import BufferedReader
from multiprocessing import Process
from pathlib import Path
from typing import cast

import pytest

from randi.domain.errors import ContractError
from randi.domain.paths import (
    MAX_INPUT_BYTES,
    is_repo_relative,
    matches_protected_glob,
    read_text_limited,
    require_repo_relative,
    validate_fs_path,
)


def test_is_repo_relative_rejects_traversal_and_absolute_forms() -> None:
    assert is_repo_relative("src/randi/cli.py")
    assert is_repo_relative("secrets/**")
    assert not is_repo_relative("")
    assert not is_repo_relative("  padded")
    assert not is_repo_relative("has\x00null")
    assert not is_repo_relative("has\nnewline")
    assert not is_repo_relative("has\rreturn")
    assert not is_repo_relative("/etc/passwd")
    assert not is_repo_relative("~/.bashrc")
    assert not is_repo_relative("C:/windows")
    assert not is_repo_relative("../secret")
    assert not is_repo_relative("foo/../bar")


def test_require_repo_relative_and_validate_fs_path(tmp_path: Path) -> None:
    assert require_repo_relative("a/b.txt", what="changed path") == "a/b.txt"
    with pytest.raises(ContractError, match="repo-relative"):
        require_repo_relative("../x", what="changed path")
    assert validate_fs_path(tmp_path / "ok.txt") == tmp_path / "ok.txt"
    with pytest.raises(ContractError, match="null"):
        validate_fs_path(Path("bad\x00name"))


def test_matches_protected_glob_invalid_pattern_is_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import PurePosixPath

    assert matches_protected_glob("secrets/a.txt", "secrets/**")
    assert not matches_protected_glob("src/a.py", "secrets/**")
    assert not matches_protected_glob("a.py", "[")

    def boom(self: PurePosixPath, pattern: str) -> bool:
        del self, pattern
        raise ValueError("bad glob")

    monkeypatch.setattr(PurePosixPath, "full_match", boom)
    assert not matches_protected_glob("secrets/a.txt", "secrets/**")


def test_read_text_limited_success_and_utf8_null_and_missing(tmp_path: Path) -> None:
    path = tmp_path / "ok.txt"
    path.write_text("hello", encoding="utf-8")
    assert read_text_limited(path, what="input") == "hello"
    with pytest.raises(ContractError, match="cannot read"):
        read_text_limited(tmp_path / "missing.txt", what="input")
    binary = tmp_path / "null.bin"
    binary.write_bytes(b"ok\x00no")
    with pytest.raises(ContractError, match="null"):
        read_text_limited(binary, what="input")
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe not utf8")
    with pytest.raises(ContractError, match="UTF-8"):
        read_text_limited(bad, what="input")


_SENTINEL_DIR = "SENTINEL_PRIVATE_DIR_9912"
_SENTINEL_FILE = "SENTINEL_FILE_9912.jsonl"


def test_read_text_limited_oserror_message_is_path_free(tmp_path: Path) -> None:
    missing = tmp_path / _SENTINEL_DIR / _SENTINEL_FILE
    with pytest.raises(ContractError, match="cannot read") as exc_info:
        read_text_limited(missing, what="input")
    message = str(exc_info.value)
    assert _SENTINEL_DIR not in message
    assert _SENTINEL_FILE not in message
    assert str(missing) not in message
    assert "Traceback" not in message


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses file mode bits")
def test_read_text_limited_permission_error_message_is_path_free(
    tmp_path: Path,
) -> None:
    folder = tmp_path / _SENTINEL_DIR
    folder.mkdir()
    path = folder / _SENTINEL_FILE
    path.write_text("sealed", encoding="utf-8")
    path.chmod(0o000)
    try:
        with pytest.raises(ContractError, match="cannot read") as exc_info:
            read_text_limited(path, what="input")
        message = str(exc_info.value)
        assert _SENTINEL_DIR not in message
        assert _SENTINEL_FILE not in message
        assert str(path) not in message
        assert "Traceback" not in message
        assert "sealed" not in message
    finally:
        path.chmod(0o644)


def test_read_text_limited_rejects_oversize_without_reading_rest(
    tmp_path: Path,
) -> None:
    path = tmp_path / "huge.txt"
    path.write_bytes(b"x" * (MAX_INPUT_BYTES + 1))
    with pytest.raises(ContractError, match="size limit"):
        read_text_limited(path, what="input")


def test_read_text_limited_rejects_directory(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="regular file"):
        read_text_limited(tmp_path, what="input")


def test_read_text_limited_rejects_character_device() -> None:
    dev_null = Path("/dev/null")
    if not dev_null.exists() or stat.S_ISREG(dev_null.stat().st_mode):
        pytest.skip("/dev/null is not a character device here")
    with pytest.raises(ContractError, match="regular file"):
        read_text_limited(dev_null, what="input")


def _read_fifo(path: str) -> None:
    read_text_limited(Path(path), what="input")


def test_read_text_limited_follows_symlink_to_regular_file(tmp_path: Path) -> None:
    target = tmp_path / "real.txt"
    target.write_text("via-link", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(target)
    assert read_text_limited(link, what="input") == "via-link"


def test_read_text_limited_nofollow_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real.txt"
    target.write_text("via-link", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(target)
    with pytest.raises(ContractError, match="symlink"):
        read_text_limited(link, what="input", follow_symlinks=False)


def test_read_text_limited_assembles_short_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "short.txt"
    path.write_text("abcdef", encoding="utf-8")
    original_fdopen = os.fdopen

    def wrapping_fdopen(fd: int, *args: object, **kwargs: object) -> BufferedReader:
        handle = cast(
            BufferedReader,
            original_fdopen(fd, *args, **kwargs),  # type: ignore[arg-type]
        )
        inner: Callable[[int | None], bytes] = handle.read

        def short_read(size: int | None = -1) -> bytes:
            if size is None or size < 0:
                return inner(-1)
            return inner(min(size, 2))

        handle.read = short_read  # type: ignore[method-assign]
        return handle

    monkeypatch.setattr(os, "fdopen", wrapping_fdopen)
    assert read_text_limited(path, max_bytes=64, what="input") == "abcdef"
    oversized = tmp_path / "over.txt"
    oversized.write_bytes(b"x" * 12)
    with pytest.raises(ContractError, match="size limit"):
        read_text_limited(oversized, max_bytes=10, what="input")


def test_read_text_limited_rejects_fifo_without_blocking(tmp_path: Path) -> None:
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    proc = Process(target=_read_fifo, args=(str(fifo),))
    proc.start()
    proc.join(timeout=3)
    alive = proc.is_alive()
    if alive:
        proc.terminate()
        proc.join(timeout=2)
    assert not alive, "read_text_limited blocked on a FIFO"
    assert proc.exitcode not in (None,)
    # Child should fail closed (non-zero) rather than hang or succeed.
    assert proc.exitcode != 0
