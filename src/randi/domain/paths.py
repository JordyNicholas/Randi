"""Repo-relative path checks (ADR 0003, ADR 0006)."""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Protocol

from randi.domain.errors import ContractError

MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_TOKENS_PER_TEXT = 20_000


class _BinaryReadable(Protocol):
    def read(self, size: int | None = -1, /) -> bytes: ...


def is_repo_relative(path: str) -> bool:
    """Return True iff `path` is a repo-relative location without traversal."""
    if path == "" or path != path.strip():
        return False
    if "\x00" in path or "\n" in path or "\r" in path:
        return False
    normalized = path.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("~"):
        return False
    if len(normalized) >= 2 and normalized[1] == ":":
        return False
    parts = normalized.split("/")
    if parts[:1] == [""]:
        return False
    return not any(part == ".." for part in parts)


def require_repo_relative(path: str, *, what: str = "path") -> str:
    if not is_repo_relative(path):
        raise ContractError(
            f"{what} must be a repo-relative path without '..' or "
            f"absolute roots: {path!r}"
        )
    return path


def validate_fs_path(path: Path) -> Path:
    """Reject null bytes in filesystem paths. Absolute paths are allowed."""
    raw = os.fspath(path)
    if "\x00" in raw:
        raise ContractError("path contains a null byte")
    return path


def matches_protected_glob(path: str, pattern: str) -> bool:
    """Match a repo-relative path against a repo-relative glob (`**` allowed)."""
    candidate = path.replace("\\", "/")
    glob = pattern.replace("\\", "/")
    try:
        return PurePosixPath(candidate).full_match(glob)
    except ValueError:
        return False


def read_text_limited(
    path: Path,
    *,
    max_bytes: int = MAX_INPUT_BYTES,
    what: str = "input",
    follow_symlinks: bool = True,
) -> str:
    """Read UTF-8 text with a hard size cap. Does not echo file contents.

    Opens the path once, checks ``S_ISREG`` on the fd (rejecting FIFOs and
    other special files), and reads at most ``max_bytes + 1`` bytes so a
    growing file cannot exceed the cap (TOCTOU). ``O_NONBLOCK`` avoids
    blocking forever on a FIFO. Bytes are assembled in a loop until EOF or
    the cap, so a short ``read`` under ``O_NONBLOCK`` on special filesystems
    cannot silently truncate a valid file. This is Python-heap bounded; it
    is not a process RSS limit.

    Symlinks are followed by default (no ``O_NOFOLLOW``): legitimate
    workspaces and fixtures may symlink configs or inputs. ``S_ISREG`` on
    the opened fd and the ``max_bytes`` cap still enforce a regular file
    and a size bound after the follow. Artifact importers pass
    ``follow_symlinks=False`` so the open uses ``O_NOFOLLOW`` and cannot
    race a symlink swap (TOCTOU).
    """
    validate_fs_path(path)
    flags = os.O_RDONLY
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    if hasattr(os, "O_NONBLOCK"):
        flags |= os.O_NONBLOCK
    if not follow_symlinks and hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = -1
    try:
        fd = os.open(os.fspath(path), flags)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ContractError(f"{what} is not a regular file")
        with os.fdopen(fd, "rb", closefd=True) as handle:
            fd = -1
            data = _read_until_eof_or_cap(handle, max_bytes)
    except ContractError:
        if fd >= 0:
            os.close(fd)
        raise
    except OSError as exc:
        if fd >= 0:
            os.close(fd)
        if not follow_symlinks and exc.errno in {errno.ELOOP, errno.EMLINK}:
            raise ContractError(f"{what} must not be a symlink") from exc
        raise ContractError(f"cannot read {what}: {type(exc).__name__}") from exc
    if len(data) > max_bytes:
        raise ContractError(f"{what} exceeds size limit")
    if b"\x00" in data:
        raise ContractError(f"{what} contains a null byte")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError(f"{what} is not valid UTF-8") from exc


def _read_until_eof_or_cap(handle: _BinaryReadable, max_bytes: int) -> bytes:
    """Assemble short reads up to ``max_bytes + 1`` bytes or EOF."""
    limit = max_bytes + 1
    chunks: list[bytes] = []
    got = 0
    while got < limit:
        remaining = limit - got
        piece = handle.read(remaining)
        if not piece:
            break
        chunks.append(piece)
        got += len(piece)
    return b"".join(chunks)
