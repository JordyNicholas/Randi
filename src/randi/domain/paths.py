"""Repo-relative path checks (ADR 0003, ADR 0006)."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from randi.domain.errors import ContractError

MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_TOKENS_PER_TEXT = 20_000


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
    path: Path, *, max_bytes: int = MAX_INPUT_BYTES, what: str = "input"
) -> str:
    """Read UTF-8 text with a hard size cap. Does not echo file contents."""
    validate_fs_path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ContractError(f"cannot read {what}: {exc}") from exc
    if size > max_bytes:
        raise ContractError(f"{what} exceeds size limit")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ContractError(f"cannot read {what}: {exc}") from exc
    if len(data) > max_bytes:
        raise ContractError(f"{what} exceeds size limit")
    if b"\x00" in data:
        raise ContractError(f"{what} contains a null byte")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError(f"{what} is not valid UTF-8") from exc
