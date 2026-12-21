"""Zero-leak Markdown reporter with escaping of untrusted fields (ADR 0006)."""

from __future__ import annotations

import html
from typing import cast

from randi.domain.infra import TRUSTED_RUN_SOURCE
from randi.domain.models import (
    GateReport,
    GuardrailResult,
    Policy,
    SliceSummary,
    SplitSummary,
    TamperFinding,
)

_LOCAL_NOTICE = (
    "`randi compare` is for local or visible runs. Use `randi run` for "
    "trusted holdout execution."
)
_TRUSTED_NOTICE = (
    "Produced by trusted `randi run` (isolated subprocess, holdout vault, "
    "digest-keyed cache)."
)


_MARKDOWN_SPECIAL = (
    ("\\", "&#92;"),
    ("[", "&#91;"),
    ("]", "&#93;"),
    ("(", "&#40;"),
    (")", "&#41;"),
    ("!", "&#33;"),
)


def sanitize_external(value: str) -> str:
    """Escape HTML, fences, and Markdown link/image syntax in untrusted text."""
    text = value.replace("\x00", "")
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = html.escape(text, quote=True)
    text = text.replace("`", "&#96;")
    for char, entity in _MARKDOWN_SPECIAL:
        text = text.replace(char, entity)
    return text


class MarkdownReporter:
    def render(self, report: GateReport) -> str:
        lines: list[str] = [
            "# Randi gate report",
            "",
            f"**Decision:** {report.decision}",
            "",
            (_TRUSTED_NOTICE if report.source == TRUSTED_RUN_SOURCE else _LOCAL_NOTICE),
            "",
            "## Policy applied",
            *_policy_lines(report.policy_applied, seed=report.seed),
            "",
            "## Reasons",
        ]
        if report.reasons:
            lines.extend(f"- {code.value}" for code in report.reasons)
        else:
            lines.append("- (none)")
        lines.extend(["", "## Warnings"])
        if report.warnings:
            lines.extend(f"- {code.value}" for code in report.warnings)
        else:
            lines.append("- (none)")
        lines.extend(["", "## Tamper findings"])
        if report.tamper_findings:
            lines.extend(_finding_line(finding) for finding in report.tamper_findings)
        else:
            lines.append("- (none)")
        has_meta = (
            report.run_id is not None
            or report.model is not None
            or report.source is not None
        )
        if has_meta:
            lines.extend(["", "## Run metadata"])
            if report.run_id is not None:
                lines.append(f"- run_id: {sanitize_external(report.run_id)}")
            if report.model is not None:
                lines.append(f"- model: {sanitize_external(report.model)}")
            if report.source is not None:
                lines.append(f"- source: {sanitize_external(report.source)}")
        lines.extend(["", "## Splits"])
        for summary in report.summaries:
            lines.extend(_split_lines(summary))
        if report.guardrails:
            lines.extend(["", "## Guardrails"])
            for item in report.guardrails:
                lines.extend(_guardrail_lines(item))
        if report.slice_summaries:
            lines.extend(["", "## Slices"])
            for item in report.slice_summaries:
                lines.extend(_slice_lines(item))
        lines.append("")
        return "\n".join(lines)


def _policy_lines(policy: Policy, *, seed: int) -> list[str]:
    defaults = Policy()
    lines = [f"- seed: {seed} ({_flag(seed, defaults.seed)})"]
    for name in Policy.model_fields:
        if name in {"schema_version", "seed"}:
            continue
        value = getattr(policy, name)
        default = getattr(defaults, name)
        lines.append(
            f"- {name}: {_format_policy_value(value)} ({_flag(value, default)})"
        )
    return lines


def _flag(value: object, default: object) -> str:
    return "default" if value == default else "override"


def _format_policy_value(value: object) -> str:
    if isinstance(value, str):
        return sanitize_external(value)
    if isinstance(value, tuple):
        return sanitize_external(repr(cast(object, value)))
    return str(value)


def _finding_line(finding: TamperFinding) -> str:
    location = (
        sanitize_external(finding.location)
        if finding.location is not None
        else "(none)"
    )
    message = sanitize_external(finding.message) if finding.message else ""
    extra = f" — {message}" if message else ""
    return (
        f"- {finding.code.value} ({finding.severity}, origin={finding.origin}, "
        f"location={location}){extra}"
    )


def _split_lines(summary: SplitSummary) -> list[str]:
    return [
        "",
        f"### {summary.split}",
        f"- n_cases: {summary.n_cases}",
        f"- k: {summary.k}",
        f"- pass_rate_baseline: {summary.pass_rate_baseline}",
        f"- pass_rate_candidate: {summary.pass_rate_candidate}",
        f"- delta: {summary.delta}",
        f"- ci_low: {summary.ci_low}",
        f"- ci_high: {summary.ci_high}",
        f"- mcnemar_b: {summary.mcnemar_b}",
        f"- mcnemar_c: {summary.mcnemar_c}",
        f"- mcnemar_p: {summary.mcnemar_p}",
        f"- pass_k_baseline: {summary.pass_k_baseline}",
        f"- pass_k_candidate: {summary.pass_k_candidate}",
        f"- abstention_rate_baseline: {summary.abstention_rate_baseline}",
        f"- abstention_rate_candidate: {summary.abstention_rate_candidate}",
        f"- confident_error_rate_baseline: {summary.confident_error_rate_baseline}",
        f"- confident_error_rate_candidate: {summary.confident_error_rate_candidate}",
        f"- infra_error_rate_baseline: {summary.infra_error_rate_baseline}",
        f"- infra_error_rate_candidate: {summary.infra_error_rate_candidate}",
    ]


def _guardrail_lines(item: GuardrailResult) -> list[str]:
    return [
        "",
        f"### {sanitize_external(item.name)}",
        f"- n_cases: {item.n_cases}",
        f"- delta: {item.delta}",
        f"- ci_low: {item.ci_low}",
        f"- ci_high: {item.ci_high}",
        f"- raw_p: {item.raw_p}",
        f"- adjusted_p: {item.adjusted_p}",
        f"- status: {item.status}",
    ]


def _slice_lines(item: SliceSummary) -> list[str]:
    return [
        "",
        f"### {sanitize_external(item.slice_name)}",
        f"- n_cases: {item.n_cases}",
        f"- pass_rate_baseline: {item.pass_rate_baseline}",
        f"- pass_rate_candidate: {item.pass_rate_candidate}",
        f"- delta: {item.delta}",
        f"- ci_low: {item.ci_low}",
        f"- ci_high: {item.ci_high}",
        f"- raw_p: {item.raw_p}",
        f"- adjusted_p: {item.adjusted_p}",
        f"- status: {item.status}",
    ]
