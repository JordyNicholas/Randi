"""CLI subprocess smoke tests and packaging metadata checks."""

from __future__ import annotations

import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

from tests.qa.support import assert_zero_leak

ROOT = Path(__file__).resolve().parents[2]
SUBCOMMANDS = (
    "compare",
    "fingerprint",
    "run",
    "check-github-event",
    "github-exit",
    "mcp",
)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["randi", *args],
        check=False,
        capture_output=True,
        text=True,
    )


def test_subcommand_help_exits_zero() -> None:
    for name in SUBCOMMANDS:
        completed = _run([name, "--help"])
        assert completed.returncode == 0, name
        assert "usage:" in completed.stdout.lower()
        assert_zero_leak(completed.stdout + completed.stderr)


def test_unknown_flags_exit_two_without_traceback() -> None:
    samples = (
        ["compare", "--not-a-real-flag"],
        ["fingerprint", "--not-a-real-flag"],
        ["run", "--not-a-real-flag"],
        ["check-github-event", "--not-a-real-flag"],
        ["github-exit", "--not-a-real-flag"],
        ["mcp", "--not-a-real-flag"],
    )
    for argv in samples:
        completed = _run(list(argv))
        blob = completed.stdout + completed.stderr
        assert completed.returncode == 2, argv
        assert "Traceback" not in blob
        assert_zero_leak(blob)


def test_missing_required_args_exit_two_without_traceback() -> None:
    samples = (
        ["compare"],
        ["fingerprint"],
        ["run"],
        ["github-exit"],
        ["mcp"],
    )
    for argv in samples:
        completed = _run(list(argv))
        blob = completed.stdout + completed.stderr
        assert completed.returncode == 2, argv
        assert "Traceback" not in blob
        assert_zero_leak(blob)


def test_pyproject_runtime_dependency_is_pydantic_only() -> None:
    payload = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = payload["project"]
    assert project["dependencies"] == ["pydantic>=2.0"]
    assert "hypothesis" not in project["dependencies"]
    assert "pytest-cov" not in project["dependencies"]
    dev = payload["dependency-groups"]["dev"]
    assert any(item.startswith("hypothesis") for item in dev)
    assert any(item.startswith("pytest-cov") for item in dev)


def test_wheel_and_sdist_runtime_requires_pydantic_only(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    completed = subprocess.run(
        [
            "uv",
            "build",
            "--out-dir",
            str(out),
            "--no-build-isolation",
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert completed.returncode == 0, completed.stderr
    wheels = list(out.glob("*.whl"))
    sdists = list(out.glob("*.tar.gz"))
    assert wheels, "wheel was not built"
    assert sdists, "sdist was not built"
    with zipfile.ZipFile(wheels[0]) as archive:
        metadata_name = next(
            name for name in archive.namelist() if name.endswith("METADATA")
        )
        metadata = archive.read(metadata_name).decode("utf-8")
    requires = [
        line.split(":", 1)[1].strip()
        for line in metadata.splitlines()
        if line.startswith("Requires-Dist:")
    ]
    runtime = [item for item in requires if "extra ==" not in item]
    assert runtime == ["pydantic>=2.0"], runtime
    with tarfile.open(sdists[0], "r:gz") as archive:
        member = next(
            item
            for item in archive.getmembers()
            if item.name.endswith("pyproject.toml")
        )
        fileobj = archive.extractfile(member)
        assert fileobj is not None
        extracted = tomllib.loads(fileobj.read().decode("utf-8"))
    assert extracted["project"]["dependencies"] == ["pydantic>=2.0"]


def test_module_entrypoint_unknown_flag() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "randi", "compare", "--definitely-not"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 2
    assert "Traceback" not in completed.stderr
