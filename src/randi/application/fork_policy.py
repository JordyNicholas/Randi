"""SEC-01 fork policy: fail closed, no I/O, no GitHub HTTP types."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from re import fullmatch
from typing import TypeGuard, cast

# Git SHA-1 object IDs are 40 hex chars; SHA-256 object IDs are 64 hex chars.
# Reject every other length (short SHAs, tags, branch names, HEAD).
IMMUTABLE_SHA = r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$"
DEFAULT_TRUSTED_BRANCHES: tuple[str, ...] = ("main",)

_DENY_PULL_REQUEST_TARGET = (
    "pull_request_target with an untrusted PR checkout is forbidden (SEC-01)"
)
_DENY_FORK_PR = (
    "untrusted fork pull_request cannot run holdout; use maintainer "
    "workflow_dispatch on an immutable 40- or 64-character commit SHA (SEC-01)"
)
_DENY_MUTABLE_REF = (
    "workflow_dispatch must pin an immutable 40- or 64-character commit SHA; "
    "branch names and mutable refs are forbidden (SEC-01)"
)
_DENY_UNTRUSTED_PUSH = "push events are allowed only on trusted branches (SEC-01)"
_DENY_MALFORMED = "GitHub event payload is missing required fields (fail closed)"
_DENY_EVENT = "GitHub event is not allowed to run holdout (fail closed)"


@dataclass(frozen=True, slots=True)
class ForkPolicyResult:
    allowed: bool
    code: str
    message: str
    commit_sha: str | None = None


def is_immutable_commit_sha(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and fullmatch(IMMUTABLE_SHA, value) is not None


def evaluate_fork_policy(
    event_name: str,
    payload: Mapping[str, object],
    *,
    trusted_branches: Sequence[str] = DEFAULT_TRUSTED_BRANCHES,
) -> ForkPolicyResult:
    """Decide whether holdout execution is allowed for a GitHub event.

    Missing or malformed fields fail closed. This function performs no I/O.
    """
    name = event_name.strip()
    if not name:
        return _deny("malformed_event", _DENY_MALFORMED)
    if name == "pull_request_target":
        return _deny("deny_pull_request_target", _DENY_PULL_REQUEST_TARGET)
    if name == "pull_request":
        return _evaluate_pull_request(payload)
    if name == "push":
        return _evaluate_push(payload, trusted_branches=trusted_branches)
    if name == "workflow_dispatch":
        return _evaluate_workflow_dispatch(payload)
    return _deny("deny_untrusted_event", _DENY_EVENT)


def _evaluate_pull_request(payload: Mapping[str, object]) -> ForkPolicyResult:
    pull = payload.get("pull_request")
    if not isinstance(pull, dict):
        return _deny("malformed_event", _DENY_MALFORMED)
    pr = cast(dict[str, object], pull)
    head = pr.get("head")
    base = pr.get("base")
    if not isinstance(head, dict) or not isinstance(base, dict):
        return _deny("malformed_event", _DENY_MALFORMED)
    head_repo = cast(dict[str, object], head).get("repo")
    base_repo = cast(dict[str, object], base).get("repo")
    if not isinstance(head_repo, dict) or not isinstance(base_repo, dict):
        return _deny("malformed_event", _DENY_MALFORMED)
    head_name = cast(dict[str, object], head_repo).get("full_name")
    base_name = cast(dict[str, object], base_repo).get("full_name")
    if not isinstance(head_name, str) or not head_name.strip():
        return _deny("malformed_event", _DENY_MALFORMED)
    if not isinstance(base_name, str) or not base_name.strip():
        return _deny("malformed_event", _DENY_MALFORMED)
    head_fork = cast(dict[str, object], head_repo).get("fork")
    if head_fork is True or head_name.strip() != base_name.strip():
        return _deny("deny_fork_pr", _DENY_FORK_PR)
    sha = cast(dict[str, object], head).get("sha")
    commit_sha = sha if is_immutable_commit_sha(sha) else None
    return ForkPolicyResult(
        allowed=True,
        code="allow_same_repo_pr",
        message="same-repository pull_request may run holdout",
        commit_sha=commit_sha,
    )


def _evaluate_push(
    payload: Mapping[str, object], *, trusted_branches: Sequence[str]
) -> ForkPolicyResult:
    ref = payload.get("ref")
    if not isinstance(ref, str) or not ref.strip():
        return _deny("malformed_event", _DENY_MALFORMED)
    allowed_refs = {f"refs/heads/{branch}" for branch in trusted_branches if branch}
    if ref not in allowed_refs:
        return _deny("deny_untrusted_push", _DENY_UNTRUSTED_PUSH)
    after = payload.get("after")
    commit_sha = after if is_immutable_commit_sha(after) else None
    return ForkPolicyResult(
        allowed=True,
        code="allow_trusted_push",
        message="push to a trusted branch may run holdout",
        commit_sha=commit_sha,
    )


def _evaluate_workflow_dispatch(payload: Mapping[str, object]) -> ForkPolicyResult:
    inputs = payload.get("inputs")
    if not isinstance(inputs, dict):
        return _deny("malformed_event", _DENY_MALFORMED)
    commit_sha = cast(dict[str, object], inputs).get("commit_sha")
    if not is_immutable_commit_sha(commit_sha):
        return _deny("deny_mutable_ref", _DENY_MUTABLE_REF)
    assert isinstance(commit_sha, str)
    return ForkPolicyResult(
        allowed=True,
        code="allow_dispatch_sha",
        message="workflow_dispatch pinned to an immutable commit SHA may run holdout",
        commit_sha=commit_sha,
    )


def _deny(code: str, message: str) -> ForkPolicyResult:
    return ForkPolicyResult(allowed=False, code=code, message=message)
