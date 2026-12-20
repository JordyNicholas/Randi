"""Runtime src/randi must not import numpy or scipy (ADR 0004)."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "randi"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_src_randi_has_no_numpy_or_scipy_imports() -> None:
    offenders: list[str] = []
    for path in ROOT.rglob("*.py"):
        imported = _imported_modules(path)
        if imported & {"numpy", "scipy", "deepeval"}:
            offenders.append(str(path.relative_to(ROOT.parent.parent)))
    assert offenders == []


def test_domain_does_not_import_adapters_or_cli() -> None:
    domain = ROOT / "domain"
    offenders: list[str] = []
    forbidden_roots = {
        "subprocess",
        "sqlite3",
        "urllib",
        "randi.adapters",
        "randi.cli",
        "randi.application",
    }
    for path in domain.rglob("*.py"):
        imported = _imported_modules(path)
        if imported & forbidden_roots or any(
            name.startswith("randi.adapters")
            or name.startswith("randi.cli")
            or name.startswith("randi.application")
            for name in imported
        ):
            offenders.append(path.name)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and (
                    node.module.startswith("randi.adapters")
                    or node.module.startswith("randi.cli")
                    or node.module.startswith("randi.application")
                    or node.module in {"subprocess", "sqlite3", "urllib"}
                    or node.module.startswith("urllib")
                )
            ):
                offenders.append(path.name)
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in forbidden_roots or alias.name.startswith(
                        ("randi.adapters", "randi.cli", "randi.application")
                    ):
                        offenders.append(path.name)
    assert offenders == []


def test_application_does_not_import_adapters() -> None:
    application = ROOT / "application"
    offenders: list[str] = []
    for path in application.rglob("*.py"):
        imported = _imported_modules(path)
        if imported & {"randi.adapters", "subprocess", "sqlite3"} or any(
            name.startswith("randi.adapters") for name in imported
        ):
            offenders.append(path.name)
    assert offenders == []


def test_ports_define_v02_including_github_reporter() -> None:
    import randi.ports as ports

    assert hasattr(ports, "EvalResultSource")
    assert hasattr(ports, "ChangeInspector")
    assert hasattr(ports, "Reporter")
    assert hasattr(ports, "AppRunner")
    assert hasattr(ports, "Scorer")
    assert hasattr(ports, "HoldoutVault")
    assert hasattr(ports, "ResultCache")
    assert hasattr(ports, "GitHubReporter")
    assert hasattr(ports, "BudgetLedger")
