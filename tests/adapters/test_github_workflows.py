"""Static SEC-05 / SEC-10 checks for the Action and example workflows."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_FILES = (
    ROOT / "action.yml",
    ROOT / "examples" / "workflows" / "randi-gate.yml",
    ROOT / "examples" / "workflows" / "randi-fork-dispatch.yml",
    ROOT / ".github" / "workflows" / "ci.yml",
)
USES_RE = re.compile(r"^\s+uses:\s+(\S+)", re.MULTILINE)
SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-fA-F]{40}$")
ACTION_AND_EXAMPLES = (
    ROOT / "action.yml",
    ROOT / "examples" / "workflows" / "randi-gate.yml",
    ROOT / "examples" / "workflows" / "randi-fork-dispatch.yml",
)


def test_third_party_actions_are_pinned_to_full_shas() -> None:
    for path in WORKFLOW_FILES:
        text = path.read_text(encoding="utf-8")
        uses = USES_RE.findall(text)
        assert uses, f"{path} has no uses: entries"
        for spec in uses:
            if spec == "./":
                continue
            assert SHA_PIN.fullmatch(spec), f"{path}: unpinned uses {spec!r}"


def test_run_blocks_do_not_interpolate_github_expressions() -> None:
    for path in ACTION_AND_EXAMPLES:
        text = path.read_text(encoding="utf-8")
        for block in _run_blocks(text):
            assert "${{" not in block, f"{path} interpolates GitHub context in run:"


def test_gate_workflow_does_not_force_pr_comments_on_push() -> None:
    text = (ROOT / "examples" / "workflows" / "randi-gate.yml").read_text(
        encoding="utf-8"
    )
    assert 'github-pr-comment: "true"' not in text
    assert "github.event_name == 'pull_request'" in text


def test_fork_dispatch_uses_trusted_run_mode() -> None:
    path = ROOT / "examples" / "workflows" / "randi-fork-dispatch.yml"
    text = path.read_text(encoding="utf-8")
    code_lines = [
        line
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    code = "\n".join(code_lines)
    assert "mode: run" in code
    assert re.search(r"^\s+mode:\s+compare\s*$", code, flags=re.MULTILINE) is None
    for line in code_lines:
        stripped = line.strip()
        if stripped.startswith(("config:", "vault:", "baseline:")):
            assert "untrusted/" not in stripped
        if "untrusted/" in stripped:
            assert "gate.toml" not in stripped
            assert ".jsonl" not in stripped


def test_action_documents_exit_mapping() -> None:
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    assert "github-exit" in text
    assert "RANDI_STRICT" in text
    assert "--cli-exit" in text


def _run_blocks(text: str) -> list[str]:
    lines = text.splitlines()
    blocks: list[str] = []
    index = 0
    while index < len(lines):
        stripped = lines[index].lstrip()
        if stripped.startswith("run:"):
            indent = len(lines[index]) - len(lines[index].lstrip())
            rest = stripped[4:].strip()
            if rest in {"|", ">", ">|", "|-", ">-", ""}:
                chunk: list[str] = []
                index += 1
                while index < len(lines):
                    line = lines[index]
                    if line.strip() == "":
                        chunk.append(line)
                        index += 1
                        continue
                    line_indent = len(line) - len(line.lstrip())
                    if line_indent <= indent:
                        break
                    chunk.append(line)
                    index += 1
                blocks.append("\n".join(chunk))
                continue
            blocks.append(rest)
        index += 1
    return blocks
