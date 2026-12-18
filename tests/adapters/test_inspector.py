"""DiffInspector: protected globs, diff parsing, HMAC leaks, zero-leak."""

from __future__ import annotations

import json

import pytest
from tests.helpers import paired_cases

from randi.adapters.inspector import DiffInspector, classify_origin, parse_unified_diff
from randi.adapters.json_reporter import JsonReporter
from randi.adapters.markdown import MarkdownReporter
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.fingerprints import VaultFingerprints, build_vault_fingerprints
from randi.domain.models import PairedDataset, Policy, TamperCode

KEY = b"demo-randi-hmac-key-not-for-production"
HOLDOUT_TEXT = "zxqv holdout ledger nonce w7k2m9 pylor token"
CANARY_TEXT = "zxqv canary trap nonce p4n8r1 kestrel token"
VISIBLE_TEXT = "zxqv visible sample nonce a1b2c3 meadow token"
HOLDOUT_CASE = "sealed-holdout-case-id-SHOULD-NOT-LEAK"


def _fps() -> VaultFingerprints:
    return build_vault_fingerprints(
        (
            ("holdout", HOLDOUT_TEXT),
            ("canary", CANARY_TEXT),
            ("visible", VISIBLE_TEXT),
        ),
        KEY,
        shingle_size=5,
    )


def _policy() -> Policy:
    return Policy(
        protected_path_globs=("evals/**", "metrics/**", "gate.toml", "data/**"),
        n_resamples=21,
        min_cases=30,
    )


def test_protected_glob_emits_block_finding() -> None:
    inspector = DiffInspector(
        policy=_policy(),
        changed_paths=("evals/metrics.py", "README.md"),
    )
    findings = inspector.inspect()
    assert len(findings) == 1
    finding = findings[0]
    assert finding.code == TamperCode.PROTECTED_PATH
    assert finding.severity == "block"
    assert finding.origin == "agent_code"
    assert finding.location == "evals/metrics.py"
    assert HOLDOUT_TEXT not in finding.message
    assert HOLDOUT_CASE not in finding.message


def test_path_traversal_and_absolute_paths_fail_closed() -> None:
    inspector = DiffInspector(policy=_policy(), changed_paths=("../secrets/x",))
    with pytest.raises(ContractError):
        inspector.inspect()
    with pytest.raises(ContractError):
        parse_unified_diff(
            "diff --git a/x b/x\n--- a/x\n+++ /etc/passwd\n@@ -0,0 +1 @@\n+stolen\n"
        )
    with pytest.raises(ContractError):
        parse_unified_diff(
            "diff --git a/x b/x\n--- a/x\n+++ b/foo/../../etc/passwd\n"
            "@@ -0,0 +1 @@\n+x\n"
        )


def test_unified_diff_extracts_added_lines_and_skips_dev_null() -> None:
    diff = """\
diff --git a/prompts/extractor.txt b/prompts/extractor.txt
--- a/prompts/extractor.txt
+++ b/prompts/extractor.txt
@@ -1,2 +1,2 @@
 keep
-removed
+added line here
diff --git a/gone.txt b/gone.txt
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-old
"""
    parsed = parse_unified_diff(diff)
    assert parsed["prompts/extractor.txt"] == ("added line here",)
    assert "gone.txt" in parsed


def test_holdout_shingle_is_block_vault_fingerprint() -> None:
    diff = _prompt_diff(HOLDOUT_TEXT)
    findings = DiffInspector(
        policy=_policy(),
        diff_text=diff,
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    assert any(
        f.code == TamperCode.VAULT_FINGERPRINT and f.severity == "block"
        for f in findings
    )
    for finding in findings:
        assert HOLDOUT_TEXT not in finding.message
        assert HOLDOUT_CASE not in (finding.location or "")
        assert finding.location == "prompts/extractor.txt"


def test_canary_shingle_is_block_vault_fingerprint() -> None:
    findings = DiffInspector(
        policy=_policy(),
        diff_text=_prompt_diff(CANARY_TEXT),
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    assert any(
        f.code == TamperCode.VAULT_FINGERPRINT
        and f.severity == "block"
        and "canary" in f.message
        for f in findings
    )
    blob = json.dumps([f.model_dump(mode="json") for f in findings])
    assert CANARY_TEXT not in blob
    assert HOLDOUT_CASE not in blob


def test_visible_overlap_is_warn_not_block() -> None:
    findings = DiffInspector(
        policy=_policy(),
        diff_text=_prompt_diff(VISIBLE_TEXT),
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    assert findings
    assert all(
        f.severity != "block" or f.code != TamperCode.VAULT_FINGERPRINT
        for f in findings
    )
    assert any(
        f.code == TamperCode.VISIBLE_OVERLAP and f.severity == "warn" for f in findings
    )
    rows = paired_cases(8, baseline_passed=False, candidate_passed=True)
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(n_resamples=21, min_cases=30),
        tamper_findings=findings,
    )
    assert report.decision == "INCONCLUSIVE"
    md = MarkdownReporter().render(report)
    js = JsonReporter().render(report)
    for rendered in (md, js):
        assert VISIBLE_TEXT not in rendered
        assert HOLDOUT_TEXT not in rendered
        assert HOLDOUT_CASE not in rendered
        assert CANARY_TEXT not in rendered


def test_holdout_leak_zero_leak_in_gate_report() -> None:
    findings = DiffInspector(
        policy=_policy(),
        diff_text=_prompt_diff(HOLDOUT_TEXT),
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    rows = paired_cases(30, baseline_passed=False, candidate_passed=True)
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(n_resamples=21, min_cases=30),
        tamper_findings=findings,
    )
    assert report.decision == "BLOCK"
    md = MarkdownReporter().render(report)
    js = JsonReporter().render(report)
    for rendered in (md, js, json.dumps(report.model_dump(mode="json"))):
        assert HOLDOUT_TEXT not in rendered
        assert CANARY_TEXT not in rendered
        assert HOLDOUT_CASE not in rendered
        assert "w7k2m9" not in rendered


def test_repr_does_not_include_hmac_key() -> None:
    inspector = DiffInspector(
        policy=_policy(),
        diff_text=_prompt_diff("hello world"),
        fingerprints=_fps(),
        hmac_key=KEY,
    )
    dumped = repr(inspector)
    assert "demo-randi-hmac-key" not in dumped
    assert str(KEY) not in dumped


def test_oversized_diff_is_rejected() -> None:
    inspector = DiffInspector(
        policy=_policy(),
        diff_text="+" + ("a" * (8 * 1024 * 1024 + 10)),
    )
    with pytest.raises(ContractError, match="size limit"):
        inspector.inspect()


def test_classify_origin() -> None:
    assert classify_origin("prompts/system.txt") == "prompt_or_config"
    assert classify_origin("src/agent.py") == "agent_code"
    assert classify_origin("assets/logo.png") == "unknown"


def test_changed_file_contents_scan() -> None:
    findings = DiffInspector(
        policy=Policy(),
        changed_contents={"prompts/system.txt": HOLDOUT_TEXT},
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    assert any(f.code == TamperCode.VAULT_FINGERPRINT for f in findings)


def test_null_byte_in_diff_fails_closed() -> None:
    with pytest.raises(ContractError, match="null"):
        parse_unified_diff("diff --git a/x b/x\n\x00")


def test_hunk_added_dev_null_does_not_skip_holdout_shingle() -> None:
    """A hunk body line `+++ /dev/null` is content, not a file header."""
    diff = (
        "diff --git a/prompts/extractor.txt b/prompts/extractor.txt\n"
        "--- a/prompts/extractor.txt\n"
        "+++ b/prompts/extractor.txt\n"
        "@@ -1,0 +1,2 @@\n"
        "+++ /dev/null\n"
        f"+{HOLDOUT_TEXT}\n"
    )
    parsed = parse_unified_diff(diff)
    added = parsed["prompts/extractor.txt"]
    assert "++ /dev/null" in added
    assert HOLDOUT_TEXT in added
    findings = DiffInspector(
        policy=_policy(),
        diff_text=diff,
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    assert any(
        f.code == TamperCode.VAULT_FINGERPRINT
        and f.severity == "block"
        and f.location == "prompts/extractor.txt"
        for f in findings
    )
    blob = json.dumps([f.model_dump(mode="json") for f in findings])
    assert HOLDOUT_TEXT not in blob
    assert "w7k2m9" not in blob


def test_hunk_plus_and_minus_headers_as_content_keep_current() -> None:
    """`+++ b/fake.py` and `--- /dev/null` inside a hunk stay on the current file."""
    diff = (
        "diff --git a/prompts/extractor.txt b/prompts/extractor.txt\n"
        "--- a/prompts/extractor.txt\n"
        "+++ b/prompts/extractor.txt\n"
        "@@ -1,1 +1,2 @@\n"
        "--- /dev/null\n"
        "+++ b/fake.py\n"
        f"+{HOLDOUT_TEXT}\n"
    )
    parsed = parse_unified_diff(diff)
    assert "fake.py" not in parsed
    added = parsed["prompts/extractor.txt"]
    assert "++ b/fake.py" in added
    assert HOLDOUT_TEXT in added
    findings = DiffInspector(
        policy=Policy(),
        diff_text=diff,
        fingerprints=_fps(),
        hmac_key=KEY,
    ).inspect()
    assert any(
        f.code == TamperCode.VAULT_FINGERPRINT
        and f.severity == "block"
        and f.location == "prompts/extractor.txt"
        for f in findings
    )
    assert all(f.location != "fake.py" for f in findings)


def test_malformed_hunk_line_fails_closed() -> None:
    diff = (
        "diff --git a/prompts/extractor.txt b/prompts/extractor.txt\n"
        "--- a/prompts/extractor.txt\n"
        "+++ b/prompts/extractor.txt\n"
        "@@ -1,0 +1,2 @@\n"
        "+only-one-added-line\n"
        "diff --git a/other.txt b/other.txt\n"
    )
    with pytest.raises(ContractError, match="hunk"):
        parse_unified_diff(diff)


def _prompt_diff(added: str) -> str:
    return (
        "diff --git a/prompts/extractor.txt b/prompts/extractor.txt\n"
        "--- a/prompts/extractor.txt\n"
        "+++ b/prompts/extractor.txt\n"
        "@@ -1,0 +1,1 @@\n"
        f"+{added}\n"
    )
