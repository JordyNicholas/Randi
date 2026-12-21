"""pytest-bdd steps for zero-dep artifact importers and security."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from tests.adapters.import_support import (
    KIND_OPENAI,
    KIND_PROMPTFOO,
    KIND_RAGAS_CSV,
    KIND_RAGAS_JSON,
    KIND_RAGAS_JSONL,
    SECRET_DOCUMENT,
    SECRET_OUTPUT,
    SECRET_PROMPT,
    ArtifactCase,
    improving_cases,
    slice_regression_cases,
    write_kind,
    write_openai_evals,
    write_promptfoo,
    write_ragas_json,
)

from randi.adapters.jsonl import JsonlSource
from randi.adapters.openai_evals_import import OpenAIEvalsImportAdapter
from randi.adapters.promptfoo_import import PromptfooImportAdapter
from randi.adapters.ragas_import import RagasImportAdapter
from randi.cli import main
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.models import GateReport, PairedDataset, Policy, ReasonCode
from randi.domain.paths import MAX_INPUT_BYTES

scenarios("artifact_importers.feature")
scenarios("artifact_importers_security.feature")

HUGE_INT = "1" * 4301
FAST = Policy(n_resamples=21, min_cases=30, seed=42)


@dataclass
class World:
    tmp: Path
    baseline: Path | None = None
    candidate: Path | None = None
    out: Path | None = None
    single: Path | None = None
    kind: str = KIND_PROMPTFOO
    slice_field: str | None = None
    import_code: int | None = None
    import_err: str = ""
    load_error: str | None = None
    report: GateReport | None = None
    symlink_target: Path | None = None
    secrets: tuple[str, ...] = field(
        default_factory=lambda: (SECRET_PROMPT, SECRET_DOCUMENT, SECRET_OUTPUT)
    )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


def _write_pair(
    world: World, kind: str, baseline: list[ArtifactCase], candidate: list[ArtifactCase]
) -> None:
    suffix = {
        KIND_PROMPTFOO: ".json",
        KIND_OPENAI: ".jsonl",
        KIND_RAGAS_JSON: ".json",
        KIND_RAGAS_JSONL: ".jsonl",
        KIND_RAGAS_CSV: ".csv",
    }[kind]
    world.kind = kind
    world.baseline = write_kind(kind, world.tmp / f"baseline{suffix}", baseline)
    world.candidate = write_kind(kind, world.tmp / f"candidate{suffix}", candidate)
    world.out = world.tmp / "paired.jsonl"


@given("paired Promptfoo artifacts that improve on holdout")
def promptfoo_improving(world: World) -> None:
    base, cand = improving_cases(30)
    _write_pair(world, KIND_PROMPTFOO, base, cand)


@given("paired OpenAI Evals JSONL artifacts that improve on holdout")
def openai_improving(world: World) -> None:
    base, cand = improving_cases(30)
    _write_pair(world, KIND_OPENAI, base, cand)


@given("paired Ragas JSON artifacts that improve on holdout")
def ragas_json_improving(world: World) -> None:
    base, cand = improving_cases(30)
    _write_pair(world, KIND_RAGAS_JSON, base, cand)


@given("paired Ragas JSONL artifacts that improve on holdout")
def ragas_jsonl_improving(world: World) -> None:
    base, cand = improving_cases(30)
    _write_pair(world, KIND_RAGAS_JSONL, base, cand)


@given("paired Ragas CSV artifacts that improve on holdout")
def ragas_csv_improving(world: World) -> None:
    base, cand = improving_cases(30)
    _write_pair(world, KIND_RAGAS_CSV, base, cand)


@given("paired Promptfoo artifacts with an overall gain and a lang:de regression")
def promptfoo_slice(world: World) -> None:
    base, cand = slice_regression_cases()
    _write_pair(world, KIND_PROMPTFOO, base, cand)
    world.slice_field = "lang"


@given("an output path that is a symlink")
def symlink_out(world: World) -> None:
    target = world.tmp / "untouched.jsonl"
    target.write_text("UNCHANGED_OUTPUT_TARGET\n", encoding="utf-8")
    link = world.tmp / "out-link.jsonl"
    link.symlink_to(target)
    world.out = link
    world.symlink_target = target


@given(parsers.parse("a {kind} artifact that is missing case_id and contains secrets"))
def missing_id(world: World, kind: str) -> None:
    world.kind = kind
    path = world.tmp / "missing"
    if kind == KIND_PROMPTFOO:
        path = path.with_suffix(".json")
        path.write_text(
            json.dumps(
                {
                    "results": {
                        "results": [
                            {
                                "success": True,
                                "prompt": {"raw": SECRET_PROMPT},
                                "testCase": {"vars": {"q": SECRET_DOCUMENT}},
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
    elif kind == KIND_OPENAI:
        path = path.with_suffix(".jsonl")
        path.write_text(
            json.dumps(
                {
                    "type": "match",
                    "prompt": SECRET_PROMPT,
                    "data": {"correct": True, "expected": SECRET_DOCUMENT},
                }
            )
            + "\n",
            encoding="utf-8",
        )
    elif kind == KIND_RAGAS_JSON:
        path = path.with_suffix(".json")
        path.write_text(
            json.dumps(
                [
                    {
                        "faithfulness": 0.9,
                        "user_input": SECRET_PROMPT,
                        "response": SECRET_OUTPUT,
                    }
                ]
            ),
            encoding="utf-8",
        )
    else:
        path = path.with_suffix(".csv")
        path.write_text(
            f"faithfulness,user_input\n0.9,{SECRET_PROMPT}\n",
            encoding="utf-8",
        )
    world.single = path


@given(
    parsers.parse("a {kind} artifact whose only id is positional and contains secrets")
)
def positional_id(world: World, kind: str) -> None:
    world.kind = kind
    case = ArtifactCase(case_id="test_case_4", passed=True, include_secrets=True)
    if kind == KIND_PROMPTFOO:
        world.single = write_promptfoo(world.tmp / "pos.json", [case])
    elif kind == KIND_OPENAI:
        world.single = write_openai_evals(world.tmp / "pos.jsonl", [case])
    else:
        world.single = write_ragas_json(world.tmp / "pos.json", [case])


@given(parsers.parse("a {kind} artifact with duplicate case_id values"))
def duplicate_id(world: World, kind: str) -> None:
    world.kind = kind
    cases = [
        ArtifactCase(case_id="same", passed=True),
        ArtifactCase(case_id="same", passed=False),
    ]
    suffix = {
        KIND_PROMPTFOO: ".json",
        KIND_OPENAI: ".jsonl",
        KIND_RAGAS_JSON: ".json",
        KIND_RAGAS_CSV: ".csv",
    }[kind]
    world.single = write_kind(kind, world.tmp / f"dup{suffix}", cases)


@given(parsers.parse("a {kind} artifact path that traverses with dot-dot"))
def traversal(world: World, kind: str) -> None:
    world.kind = kind
    real = world.tmp / "real.json"
    real.write_text("{" + json.dumps(SECRET_PROMPT)[1:], encoding="utf-8")
    world.single = world.tmp / ".." / world.tmp.name / "real.json"


@given(parsers.parse("a {kind} artifact behind a symlink that contains secrets"))
def symlink_in(world: World, kind: str) -> None:
    world.kind = kind
    case = [ArtifactCase(case_id="keep", passed=True, include_secrets=True)]
    suffix = {
        KIND_PROMPTFOO: ".json",
        KIND_OPENAI: ".jsonl",
        KIND_RAGAS_JSON: ".json",
        KIND_RAGAS_CSV: ".csv",
    }[kind]
    real = write_kind(kind, world.tmp / f"real{suffix}", case)
    link = world.tmp / f"link{suffix}"
    link.symlink_to(real)
    world.single = link


@given(parsers.parse("a {kind} artifact with JSON nesting deeper than 128"))
def deep_json(world: World, kind: str) -> None:
    world.kind = kind
    nested = "{" * 129 + "}" * 129
    if kind == KIND_OPENAI:
        path = world.tmp / "deep.jsonl"
        path.write_text(nested + "\n", encoding="utf-8")
    else:
        path = world.tmp / "deep.json"
        path.write_text(nested, encoding="utf-8")
    world.single = path


@given(parsers.parse("an oversized {kind} artifact"))
def oversized(world: World, kind: str) -> None:
    world.kind = kind
    suffix = {KIND_PROMPTFOO: ".json", KIND_OPENAI: ".jsonl", KIND_RAGAS_CSV: ".csv"}[
        kind
    ]
    path = world.tmp / f"huge{suffix}"
    path.write_bytes(b"x" * (MAX_INPUT_BYTES + 1))
    world.single = path


@given(
    parsers.parse("a {kind} artifact containing an integer with more than 4300 digits")
)
def huge_int(world: World, kind: str) -> None:
    world.kind = kind
    blob = '{"score": ' + HUGE_INT + ', "prompt": "' + SECRET_PROMPT + '"}'
    if kind == KIND_OPENAI:
        path = world.tmp / "hugeint.jsonl"
        path.write_text(blob + "\n", encoding="utf-8")
    else:
        path = world.tmp / "hugeint.json"
        path.write_text(blob, encoding="utf-8")
    world.single = path


@when("I import them as promptfoo with split holdout")
def import_promptfoo(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(world, "promptfoo", capsys, extra=["--split", "holdout"])


@when("I import them as openai-evals with split holdout")
def import_openai(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(world, "openai-evals", capsys, extra=["--split", "holdout"])


@when("I import them as ragas json with split holdout")
def import_ragas_json(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(
        world, "ragas", capsys, extra=["--split", "holdout", "--format", "json"]
    )


@when("I import them as ragas jsonl with split holdout")
def import_ragas_jsonl(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(
        world, "ragas", capsys, extra=["--split", "holdout", "--format", "jsonl"]
    )


@when("I import them as ragas csv with split holdout")
def import_ragas_csv(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(world, "ragas", capsys, extra=["--split", "holdout", "--format", "csv"])


@when("I import them as promptfoo with slice field lang")
def import_promptfoo_slice(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(
        world,
        "promptfoo",
        capsys,
        extra=["--split", "holdout", "--slice-field", "lang"],
    )


@when(parsers.parse("I import that single artifact as {kind}"))
def import_single(world: World, kind: str) -> None:
    assert world.single is not None
    world.kind = kind
    try:
        if kind == KIND_PROMPTFOO:
            PromptfooImportAdapter(world.single, variant="baseline").load()
        elif kind == KIND_OPENAI:
            OpenAIEvalsImportAdapter(world.single, variant="baseline").load()
        elif kind == KIND_RAGAS_CSV:
            RagasImportAdapter(
                world.single, variant="baseline", artifact_format="csv"
            ).load()
        else:
            RagasImportAdapter(
                world.single, variant="baseline", artifact_format="json"
            ).load()
    except ContractError as exc:
        world.load_error = str(exc)
        world.import_code = 2
        world.import_err = str(exc)
        return
    world.import_code = 0


@when("I run the promotion gate on the imported JSONL")
def run_gate(world: World) -> None:
    assert world.out is not None
    rows = JsonlSource(world.out).load()
    world.report = evaluate(PairedDataset(results=rows), policy=FAST)


@when("I run the promotion gate with pre-declared slice lang:de")
def run_gate_slice(world: World) -> None:
    assert world.out is not None
    rows = JsonlSource(world.out).load()
    policy = FAST.model_copy(
        update={"slices": ("lang:de",), "min_slice_n": 20, "strict_slices": False}
    )
    world.report = evaluate(PairedDataset(results=rows), policy=policy)


@then("the import succeeds")
def import_ok(world: World) -> None:
    assert world.import_code == 0, world.import_err
    assert world.out is not None
    assert world.out.is_file()


@then("the imported JSONL is a valid paired dataset")
def valid_pair(world: World) -> None:
    assert world.out is not None
    rows = JsonlSource(world.out).load()
    dataset = PairedDataset(results=rows)
    assert dataset.k == 1
    dumped = world.out.read_text(encoding="utf-8")
    for secret in world.secrets:
        assert secret not in dumped


@then("the gate decision is APPROVE")
def approve(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "APPROVE"


@then("the gate decision is BLOCK")
def blocked(world: World) -> None:
    assert world.report is not None
    assert world.report.decision == "BLOCK"


@then("the reasons include SLICE_REGRESSION")
def slice_regression(world: World) -> None:
    assert world.report is not None
    assert ReasonCode.SLICE_REGRESSION in world.report.reasons


@then("the import fails")
def import_fails(world: World) -> None:
    assert world.import_code == 2
    assert world.load_error or world.import_err


@then("the error does not contain artifact secrets")
def no_secrets(world: World) -> None:
    blob = (world.import_err or "") + (world.load_error or "")
    for secret in world.secrets:
        assert secret not in blob
    assert "Traceback" not in blob


@then("the error mentions positional")
def mentions_positional(world: World) -> None:
    blob = (world.import_err or "") + (world.load_error or "")
    assert "positional" in blob.lower()


@then("the error mentions duplicate")
def mentions_duplicate(world: World) -> None:
    blob = (world.import_err or "") + (world.load_error or "")
    assert "duplicate" in blob.lower()


@then("the error mentions size")
def mentions_size(world: World) -> None:
    blob = (world.import_err or "") + (world.load_error or "")
    assert "size" in blob.lower()


@then("the error does not contain the huge integer")
def no_huge_int(world: World) -> None:
    blob = (world.import_err or "") + (world.load_error or "")
    assert HUGE_INT not in blob
    assert SECRET_PROMPT not in blob


@then("the symlink target is unchanged")
def symlink_unchanged(world: World) -> None:
    assert world.symlink_target is not None
    assert (
        world.symlink_target.read_text(encoding="utf-8") == "UNCHANGED_OUTPUT_TARGET\n"
    )


def _run_import(
    world: World,
    command: str,
    capsys: pytest.CaptureFixture[str],
    *,
    extra: list[str],
) -> None:
    assert world.baseline is not None
    assert world.candidate is not None
    assert world.out is not None
    argv = [
        "import",
        command,
        "--baseline",
        str(world.baseline),
        "--candidate",
        str(world.candidate),
        "--out",
        str(world.out),
        *extra,
    ]
    world.import_code = main(argv)
    captured = capsys.readouterr()
    world.import_err = captured.err
    for secret in world.secrets:
        assert secret not in captured.out
        assert secret not in captured.err
