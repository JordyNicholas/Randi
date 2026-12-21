"""Smoke tests for package import, version, and layout."""

from __future__ import annotations

from importlib.metadata import requires, version
from importlib.resources import files

import randi
import randi.adapters
import randi.application
import randi.cli
import randi.domain
import randi.ports


def test_package_import_exposes_version() -> None:
    assert isinstance(randi.__version__, str)
    assert randi.__version__
    assert randi.__version__ == version("randi")
    assert randi.__version__ == "0.4.0"


def test_hexagonal_packages_import() -> None:
    assert randi.domain.__doc__
    assert randi.ports.__doc__
    assert randi.adapters.__doc__
    assert randi.application.__doc__
    assert randi.cli.__doc__


def test_package_is_typed() -> None:
    typed_marker = files("randi") / "py.typed"
    assert typed_marker.is_file()


def test_runtime_depends_on_pydantic_only() -> None:
    declared = requires("randi") or []
    names = {_requirement_name(requirement).lower() for requirement in declared}
    assert "pydantic" in names
    assert "numpy" not in names
    assert "scipy" not in names
    assert "deepeval" not in names


def _requirement_name(requirement: str) -> str:
    name = requirement.split(";")[0].strip()
    for separator in ("[", "<", ">", "=", "!", "~", " "):
        name = name.split(separator, maxsplit=1)[0]
    return name
