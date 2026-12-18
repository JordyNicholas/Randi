"""SEC-01 fork policy: fail closed on untrusted GitHub events."""

from __future__ import annotations

from randi.application.fork_policy import evaluate_fork_policy, is_immutable_commit_sha

IMMUTABLE = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
IMMUTABLE_SHA256 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


def _pr_payload(
    *, head_full: str, base_full: str, fork: bool, sha: str = IMMUTABLE
) -> dict[str, object]:
    return {
        "pull_request": {
            "number": 12,
            "head": {
                "sha": sha,
                "repo": {"full_name": head_full, "fork": fork},
            },
            "base": {"repo": {"full_name": base_full}},
        }
    }


def test_untrusted_fork_pull_request_is_denied() -> None:
    result = evaluate_fork_policy(
        "pull_request",
        _pr_payload(
            head_full="alice/randi", base_full="JordyNicholas/Randi", fork=True
        ),
    )
    assert result.allowed is False
    assert result.code == "deny_fork_pr"


def test_fork_flag_false_but_different_full_name_is_denied() -> None:
    result = evaluate_fork_policy(
        "pull_request",
        _pr_payload(
            head_full="alice/randi", base_full="JordyNicholas/Randi", fork=False
        ),
    )
    assert result.allowed is False


def test_same_repo_pull_request_is_allowed() -> None:
    result = evaluate_fork_policy(
        "pull_request",
        _pr_payload(
            head_full="JordyNicholas/Randi",
            base_full="JordyNicholas/Randi",
            fork=False,
        ),
    )
    assert result.allowed is True
    assert result.commit_sha == IMMUTABLE


def test_pull_request_target_is_denied() -> None:
    result = evaluate_fork_policy(
        "pull_request_target",
        _pr_payload(
            head_full="JordyNicholas/Randi",
            base_full="JordyNicholas/Randi",
            fork=False,
        ),
    )
    assert result.allowed is False
    assert result.code == "deny_pull_request_target"


def test_workflow_dispatch_mutable_ref_is_denied() -> None:
    result = evaluate_fork_policy(
        "workflow_dispatch", {"inputs": {"commit_sha": "main"}}
    )
    assert result.allowed is False
    assert result.code == "deny_mutable_ref"


def test_workflow_dispatch_head_is_denied() -> None:
    result = evaluate_fork_policy(
        "workflow_dispatch", {"inputs": {"commit_sha": "HEAD"}}
    )
    assert result.allowed is False


def test_workflow_dispatch_short_sha_is_denied() -> None:
    result = evaluate_fork_policy(
        "workflow_dispatch", {"inputs": {"commit_sha": "abc1234"}}
    )
    assert result.allowed is False


def test_workflow_dispatch_immutable_sha_is_allowed() -> None:
    result = evaluate_fork_policy(
        "workflow_dispatch", {"inputs": {"commit_sha": IMMUTABLE}}
    )
    assert result.allowed is True
    assert result.commit_sha == IMMUTABLE


def test_workflow_dispatch_immutable_sha256_is_allowed() -> None:
    result = evaluate_fork_policy(
        "workflow_dispatch", {"inputs": {"commit_sha": IMMUTABLE_SHA256}}
    )
    assert result.allowed is True
    assert result.commit_sha == IMMUTABLE_SHA256


def test_workflow_dispatch_wrong_length_hex_is_denied() -> None:
    for length in (39, 41, 48, 63, 65):
        result = evaluate_fork_policy(
            "workflow_dispatch", {"inputs": {"commit_sha": "a" * length}}
        )
        assert result.allowed is False, length
        assert result.code == "deny_mutable_ref"


def test_push_to_main_is_allowed() -> None:
    result = evaluate_fork_policy(
        "push", {"ref": "refs/heads/main", "after": IMMUTABLE}
    )
    assert result.allowed is True


def test_push_to_feature_is_denied() -> None:
    result = evaluate_fork_policy(
        "push", {"ref": "refs/heads/feature", "after": IMMUTABLE}
    )
    assert result.allowed is False


def test_missing_fields_fail_closed() -> None:
    result = evaluate_fork_policy("pull_request", {})
    assert result.allowed is False
    assert result.code == "malformed_event"
    result = evaluate_fork_policy("workflow_dispatch", {"inputs": {}})
    assert result.allowed is False
    result = evaluate_fork_policy("", {"ref": "refs/heads/main"})
    assert result.allowed is False
    result = evaluate_fork_policy("schedule", {"schedule": "0 0 * * *"})
    assert result.allowed is False


def test_is_immutable_commit_sha() -> None:
    assert is_immutable_commit_sha(IMMUTABLE) is True
    assert is_immutable_commit_sha(IMMUTABLE_SHA256) is True
    assert is_immutable_commit_sha("main") is False
    assert is_immutable_commit_sha("HEAD") is False
    assert is_immutable_commit_sha("abc1234") is False
    assert is_immutable_commit_sha("a" * 39) is False
    assert is_immutable_commit_sha("a" * 41) is False
    assert is_immutable_commit_sha("a" * 63) is False
    assert is_immutable_commit_sha("a" * 65) is False
    assert is_immutable_commit_sha("gggggggggggggggggggggggggggggggggggggggg") is False
    assert is_immutable_commit_sha(1) is False
