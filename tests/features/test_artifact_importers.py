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
from randi.domain.models import (
    CaseResult,
    GateReport,
    PairedDataset,
    Policy,
    ReasonCode,
)
from randi.domain.paths import MAX_INPUT_BYTES

scenarios("artifact_importers.feature")
scenarios("artifact_importers_security.feature")
scenarios("artifact_importers_review_notes.feature")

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
    loaded: tuple[CaseResult, ...] | None = None
    symlink_target: Path | None = None
    secrets: tuple[str, ...] = field(
        default_factory=lambda: (SECRET_PROMPT, SECRET_DOCUMENT, SECRET_OUTPUT)
    )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


def _suffix(kind: str) -> str:
    return {
        KIND_PROMPTFOO: ".json",
        KIND_OPENAI: ".jsonl",
        KIND_RAGAS_JSON: ".json",
        KIND_RAGAS_JSONL: ".jsonl",
        KIND_RAGAS_CSV: ".csv",
    }[kind]


def _write_pair(
    world: World, kind: str, baseline: list[ArtifactCase], candidate: list[ArtifactCase]
) -> None:
    suffix = _suffix(kind)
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


@given("paired Ragas CSV artifacts that improve on holdout")
def ragas_csv_improving(world: World) -> None:
    base, cand = improving_cases(30)
    _write_pair(world, KIND_RAGAS_CSV, base, cand)


@given("paired Ragas JSONL artifacts that improve on holdout")
def ragas_jsonl_improving(world: World) -> None:
    base, cand = improving_cases(30)
    _write_pair(world, KIND_RAGAS_JSONL, base, cand)


@given("paired Promptfoo artifacts whose slice values disagree")
def promptfoo_slice_mismatch(world: World) -> None:
    base = [ArtifactCase(case_id="h-0", passed=False, slice_value="lang:en")]
    cand = [ArtifactCase(case_id="h-0", passed=True, slice_value="lang:de")]
    _write_pair(world, KIND_PROMPTFOO, base, cand)
    world.slice_field = "lang"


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
    elif kind == KIND_RAGAS_JSONL:
        path = path.with_suffix(".jsonl")
        path.write_text(
            json.dumps(
                {
                    "faithfulness": 0.9,
                    "user_input": SECRET_PROMPT,
                    "response": SECRET_OUTPUT,
                }
            )
            + "\n",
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
    suffix = _suffix(kind)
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
    suffix = _suffix(kind)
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


@when("I import them as ragas csv with split holdout")
def import_ragas_csv(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(world, "ragas", capsys, extra=["--split", "holdout", "--format", "csv"])


@when("I import them as ragas jsonl with split holdout")
def import_ragas_jsonl(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _run_import(
        world, "ragas", capsys, extra=["--split", "holdout", "--format", "jsonl"]
    )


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
    _load_single(world, kind, slice_field=None)


@when(
    parsers.parse(
        "I import that single artifact as {kind} with slice field {slice_field}"
    )
)
def import_single_slice(world: World, kind: str, slice_field: str) -> None:
    _load_single(world, kind, slice_field=slice_field)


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


@then("the single-artifact import succeeds")
def single_import_ok(world: World) -> None:
    assert world.import_code == 0, world.import_err
    assert world.loaded is not None
    assert world.loaded


@then("the imported case does not treat the slice field as a metric")
def slice_field_not_metric(world: World) -> None:
    assert world.loaded is not None
    row = world.loaded[0]
    names = {metric.name for metric in row.metrics}
    assert "tier" not in names
    assert "faithfulness" in names
    assert row.slices == ("0",)
    assert row.passed is True


@then(parsers.parse("the error does not contain the JSON constant {constant}"))
def no_json_constant(world: World, constant: str) -> None:
    blob = (world.import_err or "") + (world.load_error or "")
    assert constant not in blob
    for secret in world.secrets:
        assert secret not in blob


@given(parsers.parse("a {kind} artifact containing a literal {constant}"))
def json_constant_artifact(world: World, kind: str, constant: str) -> None:
    world.kind = kind
    payload = (
        '{"case_id": "keep", "success": true, "passed": true, "score": '
        + constant
        + ', "faithfulness": '
        + constant
        + ', "prompt": "'
        + SECRET_PROMPT
        + '"}'
    )
    if kind == KIND_PROMPTFOO:
        world.single = world.tmp / "const.json"
        world.single.write_text(
            '{"results": {"results": [' + payload + "]}}",
            encoding="utf-8",
        )
    elif kind in {KIND_OPENAI, KIND_RAGAS_JSONL}:
        world.single = world.tmp / "const.jsonl"
        world.single.write_text(payload + "\n", encoding="utf-8")
    else:
        world.single = world.tmp / "const.json"
        world.single.write_text(payload, encoding="utf-8")


@given("a ragas-csv artifact with duplicate column headers")
def ragas_dup_headers(world: World) -> None:
    world.kind = KIND_RAGAS_CSV
    path = world.tmp / "dup.csv"
    path.write_text("case_id,case_id\na,a\n", encoding="utf-8")
    world.single = path


@given("a ragas-csv artifact with 257 columns")
def ragas_too_many_cols(world: World) -> None:
    world.kind = KIND_RAGAS_CSV
    names = ["case_id"] + [f"c{i}" for i in range(256)]
    path = world.tmp / "wide.csv"
    path.write_text(
        ",".join(names) + "\n" + ",".join(["x"] * 257) + "\n",
        encoding="utf-8",
    )
    world.single = path


@given("a ragas-csv artifact with a ragged row")
def ragas_ragged(world: World) -> None:
    world.kind = KIND_RAGAS_CSV
    path = world.tmp / "ragged.csv"
    path.write_text("case_id,faithfulness,passed\nkeep,0.9\n", encoding="utf-8")
    world.single = path


@given("an openai-evals artifact with a truncated JSONL line")
def openai_truncated(world: World) -> None:
    world.kind = KIND_OPENAI
    path = world.tmp / "trunc.jsonl"
    path.write_text(
        '{"type": "match", "sample_id": "a", "data": {"correct":\n',
        encoding="utf-8",
    )
    world.single = path


@given("an openai-evals artifact with a non-object JSONL line")
def openai_non_object(world: World) -> None:
    world.kind = KIND_OPENAI
    path = world.tmp / "arr.jsonl"
    path.write_text("[1, 2, 3]\n", encoding="utf-8")
    world.single = path


@given("a Ragas JSON artifact with a numeric-looking custom slice field")
def ragas_numeric_slice(world: World) -> None:
    world.kind = KIND_RAGAS_JSON
    world.slice_field = "tier"
    path = world.tmp / "tier.json"
    path.write_text(
        json.dumps({"case_id": "keep", "faithfulness": 0.9, "tier": "0"}),
        encoding="utf-8",
    )
    world.single = path


@given("an openai-evals artifact with duplicate metrics events")
def openai_dup_metrics(world: World) -> None:
    world.kind = KIND_OPENAI
    path = world.tmp / "dup-metrics.jsonl"
    path.write_text(
        json.dumps({"type": "metrics", "sample_id": "a", "data": {"accuracy": 0.9}})
        + "\n"
        + json.dumps({"type": "metrics", "sample_id": "a", "data": {"accuracy": 0.1}})
        + "\n",
        encoding="utf-8",
    )
    world.single = path


@given("an openai-evals artifact with conflicting slices")
def openai_conflict_slices(world: World) -> None:
    world.kind = KIND_OPENAI
    path = world.tmp / "conflict.jsonl"
    path.write_text(
        json.dumps(
            {
                "type": "match",
                "sample_id": "a",
                "lang": "en",
                "data": {"correct": True},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "metrics",
                "sample_id": "a",
                "lang": "de",
                "data": {"accuracy": 1.0},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    world.single = path


def _load_single(world: World, kind: str, *, slice_field: str | None) -> None:
    assert world.single is not None
    world.kind = kind
    if slice_field is None:
        slice_field = world.slice_field
    try:
        if kind == KIND_PROMPTFOO:
            rows = PromptfooImportAdapter(
                world.single, variant="baseline", slice_field=slice_field
            ).load()
        elif kind == KIND_OPENAI:
            rows = OpenAIEvalsImportAdapter(
                world.single, variant="baseline", slice_field=slice_field
            ).load()
        elif kind == KIND_RAGAS_CSV:
            rows = RagasImportAdapter(
                world.single,
                variant="baseline",
                artifact_format="csv",
                slice_field=slice_field,
            ).load()
        elif kind == KIND_RAGAS_JSONL:
            rows = RagasImportAdapter(
                world.single,
                variant="baseline",
                artifact_format="jsonl",
                slice_field=slice_field,
            ).load()
        else:
            rows = RagasImportAdapter(
                world.single,
                variant="baseline",
                artifact_format="json",
                slice_field=slice_field,
            ).load()
    except ContractError as exc:
        world.load_error = str(exc)
        world.import_code = 2
        world.import_err = str(exc)
        return
    world.loaded = rows
    world.import_code = 0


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
