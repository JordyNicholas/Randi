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
FORBIDDEN_IN_RUN = ("${{ inputs.", "${{ github.event.")


def test_third_party_actions_are_pinned_to_full_shas() -> None:
    for path in WORKFLOW_FILES:
        text = path.read_text(encoding="utf-8")
        uses = USES_RE.findall(text)
        assert uses, f"{path} has no uses: entries"
        for spec in uses:
            if spec == "./":
                continue
            assert SHA_PIN.fullmatch(spec), f"{path}: unpinned uses {spec!r}"


def test_run_blocks_do_not_interpolate_untrusted_github_context() -> None:
    for path in WORKFLOW_FILES:
        text = path.read_text(encoding="utf-8")
        for block in _run_blocks(text):
            for needle in FORBIDDEN_IN_RUN:
                assert needle not in block, f"{path} interpolates {needle} in run:"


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
