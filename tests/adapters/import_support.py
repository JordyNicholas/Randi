"""Builders for synthetic Promptfoo / OpenAI Evals / Ragas artifacts.

Fixtures are synthetic. Secret markers exist only so tests can prove
importers never echo prompts, documents, or outputs.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import cast

SECRET_PROMPT = "SECRET_PROMPT_MUST_NOT_LEAK_zxqv"
SECRET_DOCUMENT = "SECRET_DOCUMENT_MUST_NOT_LEAK_pylor"
SECRET_OUTPUT = "SECRET_OUTPUT_MUST_NOT_LEAK_w7k2"

KIND_PROMPTFOO = "promptfoo"
KIND_OPENAI = "openai-evals"
KIND_RAGAS_JSON = "ragas-json"
KIND_RAGAS_JSONL = "ragas-jsonl"
KIND_RAGAS_CSV = "ragas-csv"


@dataclass(frozen=True, slots=True)
class ArtifactCase:
    case_id: str
    passed: bool
    slice_value: str | None = None
    latency_ms: float | None = 12.5
    cost_usd: float | None = 0.01
    tokens_in: int | None = 11
    tokens_out: int | None = 7
    score: float | None = None
    include_secrets: bool = False


def improving_cases(
    n: int, *, prefix: str = "h"
) -> tuple[list[ArtifactCase], list[ArtifactCase]]:
    baseline = [
        ArtifactCase(case_id=f"{prefix}-{i}", passed=False, score=0.2) for i in range(n)
    ]
    candidate = [
        ArtifactCase(case_id=f"{prefix}-{i}", passed=True, score=0.9) for i in range(n)
    ]
    return baseline, candidate


def slice_regression_cases() -> tuple[list[ArtifactCase], list[ArtifactCase]]:
    baseline = [
        ArtifactCase(case_id=f"en-{i}", passed=False, score=0.2, slice_value="lang:en")
        for i in range(30)
    ]
    candidate = [
        ArtifactCase(case_id=f"en-{i}", passed=True, score=0.9, slice_value="lang:en")
        for i in range(30)
    ]
    de_base = [
        ArtifactCase(case_id=f"de-{i}", passed=True, score=0.9, slice_value="lang:de")
        for i in range(20)
    ]
    de_cand = [
        ArtifactCase(case_id=f"de-{i}", passed=False, score=0.1, slice_value="lang:de")
        for i in range(20)
    ]
    return [*baseline, *de_base], [*candidate, *de_cand]


def write_promptfoo(path: Path, cases: list[ArtifactCase]) -> Path:
    results: list[dict[str, object]] = []
    for case in cases:
        score = case.score if case.score is not None else (1.0 if case.passed else 0.0)
        item: dict[str, object] = {
            "success": case.passed,
            "score": score,
            "latencyMs": case.latency_ms,
            "cost": case.cost_usd,
            "tokenUsage": {
                "prompt": case.tokens_in,
                "completion": case.tokens_out,
            },
            "testCase": {
                "vars": {"case_id": case.case_id},
                "metadata": {},
            },
        }
        test_case = cast(dict[str, object], item["testCase"])
        inner_vars = cast(dict[str, object], test_case["vars"])
        if case.slice_value is not None:
            inner_vars["lang"] = case.slice_value
        if case.include_secrets:
            item["prompt"] = {"raw": SECRET_PROMPT}
            item["response"] = {"output": SECRET_OUTPUT}
            inner_vars["document"] = SECRET_DOCUMENT
        results.append(item)
    path.write_text(
        json.dumps(
            {"evalId": "synthetic", "results": {"version": 3, "results": results}}
        ),
        encoding="utf-8",
    )
    return path


def write_openai_evals(path: Path, cases: list[ArtifactCase]) -> Path:
    lines: list[str] = [
        json.dumps({"type": "spec", "spec": {"name": "synthetic-eval"}}),
    ]
    for case in cases:
        score = case.score if case.score is not None else (1.0 if case.passed else 0.0)
        match: dict[str, object] = {
            "type": "match",
            "sample_id": case.case_id,
            "data": {
                "correct": case.passed,
                "expected": SECRET_DOCUMENT if case.include_secrets else "gold",
                "picked": SECRET_OUTPUT if case.include_secrets else "pred",
            },
        }
        if case.slice_value is not None:
            match["lang"] = case.slice_value
        metrics: dict[str, object] = {
            "type": "metrics",
            "sample_id": case.case_id,
            "data": {
                "accuracy": score,
                "latency_ms": case.latency_ms,
                "cost_usd": case.cost_usd,
                "tokens_in": case.tokens_in,
                "tokens_out": case.tokens_out,
            },
        }
        if case.include_secrets:
            match["prompt"] = SECRET_PROMPT
        lines.append(json.dumps(match))
        lines.append(json.dumps(metrics))
    lines.append(
        json.dumps({"type": "final_report", "final_report": {"accuracy": 0.5}})
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_ragas_json(path: Path, cases: list[ArtifactCase]) -> Path:
    records = [_ragas_record(case) for case in cases]
    path.write_text(json.dumps({"scores": records}), encoding="utf-8")
    return path


def write_ragas_jsonl(path: Path, cases: list[ArtifactCase]) -> Path:
    path.write_text(
        "\n".join(json.dumps(_ragas_record(case)) for case in cases) + "\n",
        encoding="utf-8",
    )
    return path


def write_ragas_csv(path: Path, cases: list[ArtifactCase]) -> Path:
    fieldnames = [
        "case_id",
        "faithfulness",
        "answer_relevancy",
        "passed",
        "latency_ms",
        "cost_usd",
        "tokens_in",
        "tokens_out",
        "lang",
        "user_input",
        "response",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for case in cases:
            score = (
                case.score if case.score is not None else (0.9 if case.passed else 0.1)
            )
            writer.writerow(
                {
                    "case_id": case.case_id,
                    "faithfulness": score,
                    "answer_relevancy": score,
                    "passed": "true" if case.passed else "false",
                    "latency_ms": "" if case.latency_ms is None else case.latency_ms,
                    "cost_usd": "" if case.cost_usd is None else case.cost_usd,
                    "tokens_in": "" if case.tokens_in is None else case.tokens_in,
                    "tokens_out": "" if case.tokens_out is None else case.tokens_out,
                    "lang": case.slice_value or "",
                    "user_input": SECRET_PROMPT if case.include_secrets else "",
                    "response": SECRET_OUTPUT if case.include_secrets else "",
                }
            )
    return path


def write_kind(kind: str, path: Path, cases: list[ArtifactCase]) -> Path:
    if kind == KIND_PROMPTFOO:
        return write_promptfoo(path, cases)
    if kind == KIND_OPENAI:
        return write_openai_evals(path, cases)
    if kind == KIND_RAGAS_JSON:
        return write_ragas_json(path, cases)
    if kind == KIND_RAGAS_JSONL:
        return write_ragas_jsonl(path, cases)
    if kind == KIND_RAGAS_CSV:
        return write_ragas_csv(path, cases)
    raise ValueError(f"unknown kind {kind}")


def cli_kind(kind: str) -> str:
    if kind.startswith("ragas"):
        return "ragas"
    return kind


def cli_format(kind: str) -> str | None:
    if kind == KIND_RAGAS_JSON:
        return "json"
    if kind == KIND_RAGAS_JSONL:
        return "jsonl"
    if kind == KIND_RAGAS_CSV:
        return "csv"
    return None


def _ragas_record(case: ArtifactCase) -> dict[str, object]:
    score = case.score if case.score is not None else (0.9 if case.passed else 0.1)
    record: dict[str, object] = {
        "case_id": case.case_id,
        "passed": case.passed,
        "faithfulness": score,
        "answer_relevancy": score,
        "latency_ms": case.latency_ms,
        "cost_usd": case.cost_usd,
        "tokens_in": case.tokens_in,
        "tokens_out": case.tokens_out,
    }
    if case.slice_value is not None:
        record["lang"] = case.slice_value
    if case.include_secrets:
        record["user_input"] = SECRET_PROMPT
        record["retrieved_contexts"] = [SECRET_DOCUMENT]
        record["response"] = SECRET_OUTPUT
    return record
