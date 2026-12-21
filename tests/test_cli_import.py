"""CLI `randi import` for zero-dep artifact importers."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.adapters.import_support import improving_cases, write_promptfoo

from randi.adapters.jsonl import JsonlSource
from randi.cli import main
from randi.domain.models import PairedDataset


def test_import_help_lists_three_importers(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["import", "--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out.lower()
    assert "promptfoo" in out
    assert "openai-evals" in out
    assert "ragas" in out


def test_promptfoo_import_cli_writes_paired_jsonl(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base, cand = improving_cases(2, prefix="cli")
    baseline = write_promptfoo(tmp_path / "b.json", base)
    candidate = write_promptfoo(tmp_path / "c.json", cand)
    out = tmp_path / "paired.jsonl"
    code = main(
        [
            "import",
            "promptfoo",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--out",
            str(out),
            "--split",
            "visible",
            "--slice-field",
            "lang",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    dataset = PairedDataset(results=JsonlSource(out).load())
    assert set(dataset.case_ids()) == {"cli-0", "cli-1"}


def test_import_without_subcommand_is_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(["import"])
    captured = capsys.readouterr()
    assert code == 2
    assert (
        "error:" in captured.err.lower()
        or "usage" in (captured.err + captured.out).lower()
    )


def test_case_id_mismatch_is_content_free(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.adapters.import_support import ArtifactCase

    baseline = write_promptfoo(
        tmp_path / "b.json", [ArtifactCase(case_id="only-base", passed=False)]
    )
    candidate = write_promptfoo(
        tmp_path / "c.json", [ArtifactCase(case_id="only-cand", passed=True)]
    )
    out = tmp_path / "paired.jsonl"
    code = main(
        [
            "import",
            "promptfoo",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--out",
            str(out),
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "only-base" not in captured.err
    assert "only-cand" not in captured.err
    assert "Traceback" not in captured.err
    assert not out.exists()


def test_non_contract_errors_are_generic_on_stderr(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.adapters.import_support import SECRET_PROMPT

    base, cand = improving_cases(1, prefix="cli")
    baseline = write_promptfoo(tmp_path / "b.json", base)
    candidate = write_promptfoo(tmp_path / "c.json", cand)
    out = tmp_path / "paired.jsonl"

    def boom(*_args: object, **_kwargs: object) -> None:
        raise ValueError(SECRET_PROMPT)

    monkeypatch.setattr("randi.cli.import_cmd.write_jsonl_atomic", boom)
    code = main(
        [
            "import",
            "promptfoo",
            "--baseline",
            str(baseline),
            "--candidate",
            str(candidate),
            "--out",
            str(out),
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "import failed" in captured.err
    assert SECRET_PROMPT not in captured.err
    assert "Traceback" not in captured.err
