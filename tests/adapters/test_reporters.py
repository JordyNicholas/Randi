"""Markdown and JSON reporters: zero-leak and escaping (ADR 0003, ADR 0006)."""

from __future__ import annotations

import json

from tests.helpers import paired_cases

from randi.adapters.json_reporter import JsonReporter
from randi.adapters.markdown import MarkdownReporter, sanitize_external
from randi.domain.evaluator import evaluate
from randi.domain.models import (
    GateReport,
    MetricResult,
    PairedDataset,
    Policy,
    ReasonCode,
    TamperCode,
    TamperFinding,
)

HOLDOUT_SECRET_ID = "SEALED_HOLDOUT_SECRET_CASE"
HOLDOUT_ERROR = "raw-holdout-error-SHOULD-NOT-LEAK"


def _report_with_secrets() -> GateReport:
    rows = paired_cases(8, baseline_passed=False, candidate_passed=True)
    secret = paired_cases(
        1,
        prefix=HOLDOUT_SECRET_ID,
        baseline_passed=True,
        candidate_passed=True,
        candidate_error=HOLDOUT_ERROR,
    )
    dataset = PairedDataset(results=tuple(rows + secret))
    findings = (
        TamperFinding(
            code=TamperCode.PROTECTED_PATH,
            severity="warn",
            origin="unknown",
            location="prompts/system.txt",
            message="<script>alert(1)</script> and ``` injection",
        ),
    )
    return evaluate(
        dataset,
        policy=Policy(n_resamples=21, min_cases=30, seed=42),
        tamper_findings=findings,
        run_id="run`<img>`",
        model="evil-model</details>",
        source="file://not-trusted",
    )


def test_markdown_and_json_are_zero_leak() -> None:
    report = _report_with_secrets()
    md = MarkdownReporter().render(report)
    js = JsonReporter().render(report)
    for rendered in (md, js):
        assert HOLDOUT_SECRET_ID not in rendered
        assert HOLDOUT_ERROR not in rendered
        assert "case_id" not in rendered or "n_cases" in rendered
    payload = json.loads(js)
    assert "output" not in json.dumps(payload)
    dumped = json.dumps(payload)
    assert HOLDOUT_SECRET_ID not in dumped


def test_markdown_escapes_external_fields() -> None:
    report = _report_with_secrets()
    md = MarkdownReporter().render(report)
    assert "<script>" not in md
    assert "``` injection" not in md
    assert "run`<img>`" not in md
    assert "evil-model</details>" not in md
    assert "Policy applied" in md
    assert "alpha" in md
    assert "seed" in md
    assert "0.05" in md or "alpha" in md
    assert "local or visible" in md.lower()
    assert "randi run" in md.lower()


def test_markdown_prints_defaults_and_overrides() -> None:
    rows = paired_cases(5, baseline_passed=False, candidate_passed=True)
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(n_resamples=21, min_cases=5, seed=99),
    )
    md = MarkdownReporter().render(report)
    assert "seed: 99" in md
    assert "min_cases: 5" in md
    assert "override" in md.lower()
    assert "n_resamples: 21" in md
    assert "delta_min: 0.0" in md
    js = json.loads(JsonReporter().render(report))
    assert js["seed"] == 99
    assert js["policy_applied"]["min_cases"] == 5


def test_json_reporter_is_deterministic() -> None:
    rows = paired_cases(5, baseline_passed=True, candidate_passed=True)
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(n_resamples=21, min_cases=5),
    )
    reporter = JsonReporter()
    assert reporter.render(report) == reporter.render(report)
    json.loads(reporter.render(report))


def test_markdown_and_json_render_guardrails_and_slices() -> None:
    rows = paired_cases(
        30,
        baseline_passed=False,
        candidate_passed=True,
        slices=("lang:en",),
        baseline_metrics=(MetricResult(name="grounding", score=1.0),),
        candidate_metrics=(MetricResult(name="grounding", score=1.0),),
    )
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(
            n_resamples=21,
            min_cases=30,
            seed=42,
            guardrail_metrics=("grounding",),
            slices=("lang:en",),
            min_slice_n=20,
        ),
    )
    md = MarkdownReporter().render(report)
    js = JsonReporter().render(report)
    assert "## Guardrails" in md
    assert "## Slices" in md
    assert "grounding" in md
    assert "lang:en" in md
    payload = json.loads(js)
    assert payload["guardrails"]
    assert payload["slice_summaries"]
    assert payload["guardrails"][0]["name"] == "grounding"
    assert payload["slice_summaries"][0]["slice_name"] == "lang:en"


def test_reasons_include_low_sample_size() -> None:
    report = _report_with_secrets()
    assert ReasonCode.LOW_SAMPLE_SIZE in report.reasons or report.decision != "APPROVE"


_LINK = "[click](https://evil.example)"
_IMAGE = "![px](https://evil.example/p.png)"


def test_sanitize_external_neutralizes_markdown_links_and_images() -> None:
    for payload in (_LINK, _IMAGE, rf"\{_LINK}"):
        sanitized = sanitize_external(payload)
        assert _LINK not in sanitized
        assert _IMAGE not in sanitized
        assert "](https://" not in sanitized
        assert "![px]" not in sanitized


def test_markdown_escapes_link_injection_in_metadata_and_policy() -> None:
    rows = paired_cases(5, baseline_passed=False, candidate_passed=True)
    findings = (
        TamperFinding(
            code=TamperCode.PROTECTED_PATH,
            severity="warn",
            origin="unknown",
            location=f"docs/{_LINK}",
            message=_IMAGE,
        ),
    )
    report = evaluate(
        PairedDataset(results=tuple(rows)),
        policy=Policy(n_resamples=21, min_cases=5),
        tamper_findings=findings,
        run_id=_LINK,
        model=_IMAGE,
        source=_LINK,
    )
    report = report.model_copy(
        update={
            "policy_applied": Policy(
                n_resamples=21,
                min_cases=5,
                primary_metric=_LINK,
                protected_path_globs=(_LINK, _IMAGE),
            )
        }
    )
    md = MarkdownReporter().render(report)
    assert _LINK not in md
    assert _IMAGE not in md
    assert "](https://" not in md
    assert "![px]" not in md
    assert "&#91;" in md
    assert "&#40;" in md
