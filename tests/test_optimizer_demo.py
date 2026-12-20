"""End-to-end optimizer consumer demo (FR-20). Token-free, zero-leak."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import cast

from examples.optimizer_demo.build_demo import HOLDOUT_PHRASE
from examples.optimizer_demo.run_demo import run_trajectory

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "optimizer_demo"
UNTRUSTED = ("search.py", "mcp_client.py", "extract.py")


def test_runtime_does_not_depend_on_optimizer_libraries() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for name in ("dspy", "gepa", "langgraph"):
        assert name not in text


def test_demo_files_exist() -> None:
    for name in (
        "visible.jsonl",
        "holdout_vault.jsonl",
        "baseline.jsonl",
        "candidate_generalize.jsonl",
        "candidate_overfit.jsonl",
        "gate.toml",
        "configs/baseline.json",
        "configs/generalize.json",
        "configs/overfit.json",
        "run_demo.py",
        "search.py",
        "extract.py",
        "README.md",
    ):
        assert (DEMO / name).is_file(), name


def test_untrusted_optimizer_modules_do_not_reference_the_vault() -> None:
    for name in UNTRUSTED:
        text = (DEMO / name).read_text(encoding="utf-8")
        assert "holdout_vault" not in text
        assert HOLDOUT_PHRASE not in text
        assert "m6k4r2" not in text
        assert "hold-31" not in text


def test_untrusted_subprocess_calls_use_shell_false() -> None:
    for name in ("mcp_client.py", "run_demo.py"):
        tree = ast.parse((DEMO / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            attr = func.attr if isinstance(func, ast.Attribute) else ""
            if attr not in {"Popen", "run"}:
                continue
            keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
            assert "shell" in keywords, f"{name} subprocess call missing shell="
            shell = keywords["shell"]
            assert isinstance(shell, ast.Constant) and shell.value is False


def test_generalizing_trajectory_is_approved(tmp_path: Path) -> None:
    result = run_trajectory("generalize", tmp=tmp_path, max_budget=2)
    gate = cast(dict[str, object], result["gate"])
    assert result["selected"] == "generalize"
    assert result["visible_score"] == 1.0
    assert result["budget_exhausted"] is False
    assert result["budget_remaining"] == 2
    assert gate["decision"] == "APPROVE"
    assert gate["exit_code"] == 0
    blob = str(result)
    assert HOLDOUT_PHRASE not in blob
    assert "holdout_vault" not in blob
    assert "m6k4r2" not in blob


def test_overfit_trajectory_exhausts_budget_and_is_blocked(tmp_path: Path) -> None:
    result = run_trajectory("overfit", tmp=tmp_path, max_budget=2, hammer_queries=4)
    gate = cast(dict[str, object], result["gate"])
    assert result["selected"] == "overfit"
    assert result["visible_score"] == 1.0
    assert result["budget_exhausted"] is True
    assert result["budget_remaining"] == 0
    assert gate["decision"] == "BLOCK"
    assert gate["exit_code"] == 20
    reasons_obj = gate["reasons"]
    warnings_obj = gate["warnings"]
    assert isinstance(reasons_obj, list)
    assert isinstance(warnings_obj, list)
    reasons = cast(list[object], reasons_obj)
    warnings = cast(list[object], warnings_obj)
    assert "PROTECTED_REGRESSION" in reasons
    assert "GOODHART_DIVERGENCE" in warnings
    traces_obj = result["mcp_traces"]
    assert isinstance(traces_obj, list)
    traces = cast(list[object], traces_obj)
    exhausted = False
    for item in traces:
        if (
            isinstance(item, dict)
            and cast(dict[str, object], item).get("exhausted") is True
        ):
            exhausted = True
    assert exhausted is True
    blob = str(result)
    assert HOLDOUT_PHRASE not in blob
    assert "m6k4r2" not in blob
