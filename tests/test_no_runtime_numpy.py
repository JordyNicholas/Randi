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
    for path in domain.rglob("*.py"):
        imported = _imported_modules(path)
        if imported & {"randi.adapters", "randi.cli"} or any(
            name.startswith("randi.adapters") or name.startswith("randi.cli")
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
                )
            ):
                offenders.append(path.name)
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("randi.adapters") or alias.name.startswith(
                        "randi.cli"
                    ):
                        offenders.append(path.name)
    assert offenders == []


def test_ports_define_only_v01_protocols() -> None:
    import randi.ports as ports

    assert hasattr(ports, "EvalResultSource")
    assert hasattr(ports, "ChangeInspector")
    assert hasattr(ports, "Reporter")
    for forbidden in (
        "AppRunner",
        "Scorer",
        "HoldoutVault",
        "ResultCache",
        "GitHubReporter",
    ):
        assert not hasattr(ports, forbidden)
