"""Fail CI when a runtime dependency uses GPL, AGPL, or LGPL."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]

COPYLEFT_PATTERN = re.compile(
    r"""
    \b
    (
        (?:A|L)?GPL(?:-?v?\d+(?:\.\d+)?\+?)? |
        GNU\s+(?:Affero\s+)?(?:Lesser\s+|Library\s+)?General\s+Public\s+License
    )
    \b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def canonicalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"pip-licenses JSON field {field!r} was not a string")
    return value


def runtime_package_names() -> set[str]:
    export = subprocess.run(
        [
            "uv",
            "export",
            "--frozen",
            "--no-dev",
            "--no-hashes",
            "--no-emit-project",
            "--format=requirements.txt",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    names: set[str] = set()
    for raw_line in export.stdout.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[<>=\[]", line, maxsplit=1)[0].strip()
        if name:
            names.add(canonicalize(name))
    return names


def installed_licenses() -> list[tuple[str, str, str]]:
    result = subprocess.run(
        [
            "pip-licenses",
            "--from=mixed",
            "--format=json",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    payload: Any = json.loads(result.stdout)
    if not isinstance(payload, list):
        raise TypeError("pip-licenses --format=json did not return a list")
    items = cast("list[Any]", payload)
    return [_license_row(item) for item in items]


def _license_row(item: Any) -> tuple[str, str, str]:
    if not isinstance(item, dict):
        raise TypeError("pip-licenses JSON row was not an object")
    row = cast("dict[str, object]", item)
    return (
        _require_str(row.get("Name"), "Name"),
        _require_str(row.get("Version"), "Version"),
        _require_str(row.get("License"), "License"),
    )


def is_copyleft(license_name: str) -> bool:
    return COPYLEFT_PATTERN.search(license_name) is not None


def is_unknown_license(license_name: str) -> bool:
    return license_name.strip() == "" or license_name.strip().upper() == "UNKNOWN"


def main() -> int:
    runtime_names = runtime_package_names()
    if not runtime_names:
        print("error: uv export --no-dev produced no runtime packages", file=sys.stderr)
        return 2

    rows = installed_licenses()
    by_name = {
        canonicalize(name): (name, version, license_name)
        for name, version, license_name in rows
    }

    missing = sorted(name for name in runtime_names if name not in by_name)
    if missing:
        print(
            "error: pip-licenses did not report runtime packages: "
            + ", ".join(missing),
            file=sys.stderr,
        )
        return 2

    copyleft: list[str] = []
    unknown: list[str] = []
    print("Runtime dependency licenses (Apache-2.0 compatible required):")
    for name in sorted(runtime_names):
        pkg_name, pkg_version, license_name = by_name[name]
        print(f"  {pkg_name} {pkg_version}: {license_name}")
        if is_unknown_license(license_name):
            unknown.append(f"{pkg_name} {pkg_version} ({license_name!r})")
        elif is_copyleft(license_name):
            copyleft.append(f"{pkg_name} {pkg_version} ({license_name})")

    if unknown:
        print(
            "error: runtime dependencies with unknown or empty licenses fail "
            "the Apache-2.0 gate:",
            file=sys.stderr,
        )
        for item in unknown:
            print(f"  {item}", file=sys.stderr)
        return 1

    if copyleft:
        print(
            "error: copyleft runtime dependencies are incompatible with "
            "Apache-2.0 distribution:",
            file=sys.stderr,
        )
        for item in copyleft:
            print(f"  {item}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
