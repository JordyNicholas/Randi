"""Repo-relative path checks (ADR 0003, ADR 0006)."""

from __future__ import annotations

from randi.domain.errors import ContractError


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
