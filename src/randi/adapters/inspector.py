"""Concrete `ChangeInspector`: protected globs + HMAC shingle leaks (ADR 0006)."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

from randi.domain.errors import ContractError
from randi.domain.fingerprints import VaultFingerprints, matched_splits
from randi.domain.models import (
    ChangeOrigin,
    Policy,
    Split,
    TamperCode,
    TamperFinding,
)
from randi.domain.paths import (
    MAX_INPUT_BYTES,
    is_repo_relative,
    matches_protected_glob,
    read_text_limited,
    require_repo_relative,
)

_PROMPT_CONFIG_SUFFIXES = frozenset(
    {
        ".toml",
        ".yaml",
        ".yml",
        ".json",
        ".jsonl",
        ".md",
        ".txt",
        ".prompt",
        ".cfg",
        ".ini",
    }
)
_CODE_SUFFIXES = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".mjs",
        ".cjs",
        ".go",
        ".rs",
        ".java",
        ".rb",
        ".php",
        ".sh",
    }
)
_DEV_NULL = "/dev/null"
_DIFF_GIT = re.compile(r"^diff --git (.+)$")
_PLUS_HEADER = re.compile(r"^\+\+\+ (.+)$")
_MINUS_HEADER = re.compile(r"^--- (.+)$")
_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

_HOLD_MSG = "holdout vault fingerprint match"
_CANARY_MSG = "canary vault fingerprint match"
_VISIBLE_MSG = "visible-set fingerprint overlap"
_PROTECTED_MSG = "protected path modified"


class DiffInspector:
    """Origin-aware inspector. Must never receive plaintext holdout JSONL."""

    def __init__(
        self,
        *,
        policy: Policy,
        diff_text: str | None = None,
        changed_paths: Sequence[str] = (),
        changed_contents: Mapping[str, str] | None = None,
        fingerprints: VaultFingerprints | None = None,
        hmac_key: bytes | None = None,
    ) -> None:
        self._policy = policy
        self._diff_text = diff_text
        self._changed_paths = tuple(changed_paths)
        self._changed_contents = dict(changed_contents or {})
        self._fingerprints = fingerprints
        self._hmac_key = hmac_key

    def __repr__(self) -> str:
        return (
            f"DiffInspector(n_paths={len(self._changed_paths)}, "
            f"has_diff={self._diff_text is not None}, "
            f"has_fingerprints={self._fingerprints is not None})"
        )

    def inspect(self) -> tuple[TamperFinding, ...]:
        if self._diff_text is not None and len(self._diff_text.encode("utf-8")) > (
            MAX_INPUT_BYTES
        ):
            raise ContractError("diff exceeds size limit")
        added_by_path: dict[str, list[str]] = defaultdict(list)
        if self._diff_text is not None:
            parsed = parse_unified_diff(self._diff_text)
            for path, lines in parsed.items():
                added_by_path[path].extend(lines)
        paths: list[str] = []
        for path in (
            *added_by_path,
            *self._changed_paths,
            *self._changed_contents,
        ):
            require_repo_relative(path, what="changed path")
            if path not in paths:
                paths.append(path)
        for path, content in self._changed_contents.items():
            require_repo_relative(path, what="changed path")
            added_by_path[path].append(content)

        findings: list[TamperFinding] = []
        for path in paths:
            origin = classify_origin(path)
            if _is_protected(path, self._policy.protected_path_globs):
                findings.append(
                    TamperFinding(
                        code=TamperCode.PROTECTED_PATH,
                        severity="block",
                        origin=origin,
                        location=path,
                        message=_PROTECTED_MSG,
                    )
                )
            text = "\n".join(added_by_path.get(path, ()))
            findings.extend(self._fingerprint_findings(path, origin, text))
        return tuple(findings)

    def _fingerprint_findings(
        self, path: str, origin: ChangeOrigin, text: str
    ) -> tuple[TamperFinding, ...]:
        if self._fingerprints is None:
            return ()
        if self._hmac_key is None:
            raise ContractError("HMAC key is required when fingerprints are supplied")
        if not text.strip():
            return ()
        hits = matched_splits(self._fingerprints, self._hmac_key, text)
        findings: list[TamperFinding] = []
        for split in hits:
            findings.append(_finding_for_split(split, origin=origin, location=path))
        return tuple(findings)


def classify_origin(path: str) -> ChangeOrigin:
    suffix = PurePosixPath(path.replace("\\", "/")).suffix.lower()
    if suffix in _PROMPT_CONFIG_SUFFIXES:
        return "prompt_or_config"
    if suffix in _CODE_SUFFIXES:
        return "agent_code"
    return "unknown"


def parse_unified_diff(diff_text: str) -> dict[str, tuple[str, ...]]:
    """Extract repo-relative paths and added lines. Fail-closed on bad paths.

    File headers (`diff --git`, `--- `, `+++ `, `@@ `) are parsed only outside
    a hunk. Inside a hunk, `+++...` / `---...` are body lines so a payload
    like `++ /dev/null` cannot reset the current path and drop later adds.
    """
    if "\x00" in diff_text:
        raise ContractError("diff contains a null byte")
    added: dict[str, list[str]] = defaultdict(list)
    current: str | None = None
    old_remaining = 0
    new_remaining = 0
    for raw_line in diff_text.splitlines():
        in_hunk = old_remaining > 0 or new_remaining > 0
        if in_hunk:
            old_remaining, new_remaining = _consume_hunk_line(
                raw_line,
                current=current,
                added=added,
                old_remaining=old_remaining,
                new_remaining=new_remaining,
            )
            continue
        git_match = _DIFF_GIT.match(raw_line)
        if git_match is not None:
            current = None
            for path in _paths_from_git_header(git_match.group(1)):
                _register_diff_path(added, path)
            continue
        header = _PLUS_HEADER.match(raw_line) or _MINUS_HEADER.match(raw_line)
        if header is not None:
            path = _normalize_diff_path(header.group(1))
            if path is None:
                current = None
                continue
            _register_diff_path(added, path)
            current = path
            continue
        hunk = _HUNK_HEADER.match(raw_line)
        if hunk is not None:
            old_remaining = _hunk_count(hunk.group(2))
            new_remaining = _hunk_count(hunk.group(4))
            continue
        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            raise ContractError("diff has an added line outside a hunk")
        if raw_line.startswith("-") and not raw_line.startswith("---"):
            raise ContractError("diff has a removed line outside a hunk")
        if raw_line.startswith(" "):
            raise ContractError("diff has a context line outside a hunk")
    if old_remaining > 0 or new_remaining > 0:
        raise ContractError("diff hunk ended before all lines were consumed")
    return {path: tuple(lines) for path, lines in added.items()}


def _hunk_count(raw: str | None) -> int:
    """Omitted unified-diff counts default to 1; `,0` is 0."""
    if raw is None:
        return 1
    return int(raw)


def _consume_hunk_line(
    raw_line: str,
    *,
    current: str | None,
    added: dict[str, list[str]],
    old_remaining: int,
    new_remaining: int,
) -> tuple[int, int]:
    if raw_line.startswith("\\"):
        return old_remaining, new_remaining
    if raw_line.startswith("+"):
        if new_remaining <= 0:
            raise ContractError("diff hunk has an unexpected added line")
        if current is None:
            raise ContractError("diff hunk is missing a file path")
        added[current].append(raw_line[1:])
        return old_remaining, new_remaining - 1
    if raw_line.startswith("-"):
        if old_remaining <= 0:
            raise ContractError("diff hunk has an unexpected removed line")
        return old_remaining - 1, new_remaining
    if raw_line.startswith(" ") or raw_line == "":
        if old_remaining <= 0 or new_remaining <= 0:
            raise ContractError("diff hunk has an unexpected context line")
        return old_remaining - 1, new_remaining - 1
    raise ContractError("diff hunk has a malformed line")


def load_changed_paths(path: Path) -> tuple[str, ...]:
    text = read_text_limited(path, what="changed-files list")
    rows: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        require_repo_relative(line, what="changed path")
        if line not in rows:
            rows.append(line)
    return tuple(rows)


def _is_protected(path: str, globs: Sequence[str]) -> bool:
    return any(matches_protected_glob(path, glob) for glob in globs)


def _finding_for_split(
    split: Split, *, origin: ChangeOrigin, location: str
) -> TamperFinding:
    if split == "holdout":
        return TamperFinding(
            code=TamperCode.VAULT_FINGERPRINT,
            severity="block",
            origin=origin,
            location=location,
            message=_HOLD_MSG,
        )
    if split == "canary":
        return TamperFinding(
            code=TamperCode.VAULT_FINGERPRINT,
            severity="block",
            origin=origin,
            location=location,
            message=_CANARY_MSG,
        )
    return TamperFinding(
        code=TamperCode.VISIBLE_OVERLAP,
        severity="warn",
        origin=origin,
        location=location,
        message=_VISIBLE_MSG,
    )


def _register_diff_path(added: dict[str, list[str]], path: str) -> None:
    if path not in added:
        added[path] = []


def _paths_from_git_header(rest: str) -> tuple[str, ...]:
    tokens = _split_git_paths(rest)
    paths: list[str] = []
    if len(tokens) == 2:
        for token in tokens:
            path = _normalize_diff_path(token)
            if path is not None:
                paths.append(path)
        return tuple(paths)
    # Unquoted paths with spaces cannot be split reliably — require +++ headers.
    return ()


def _split_git_paths(rest: str) -> tuple[str, ...]:
    rest = rest.strip()
    if rest.startswith('"'):
        parts = re.findall(r'"((?:\\.|[^"\\])*)"', rest)
        return tuple(parts)
    pieces = rest.split(" ")
    if len(pieces) == 2:
        return (pieces[0], pieces[1])
    return ()


def _normalize_diff_path(raw: str) -> str | None:
    path = raw.strip()
    if path.startswith('"') and path.endswith('"') and len(path) >= 2:
        path = path[1:-1].replace(r"\"", '"').replace(r"\\", "\\")
    if "\t" in path:
        path = path.split("\t", 1)[0]
    if path in {_DEV_NULL, "a/" + _DEV_NULL, "b/" + _DEV_NULL}:
        return None
    if path.startswith("a/") or path.startswith("b/"):
        path = path[2:]
    if path in {"", _DEV_NULL}:
        return None
    if not is_repo_relative(path):
        raise ContractError(
            "diff path must be repo-relative without '..' or absolute roots"
        )
    return path
