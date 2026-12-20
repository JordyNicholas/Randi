"""pytest-bdd steps for HMAC shingle calibration (ADR 0011)."""

from __future__ import annotations

import re
from dataclasses import dataclass

import pytest
from examples.shingle_calibration.corpus import (
    CALIBRATION_HMAC_KEY,
    candidate_documents,
    holdout_records,
    leak_needles,
)
from examples.shingle_calibration.sweep import CalibrationReport, run_calibration
from pytest_bdd import given, parsers, scenarios, then, when

from randi.adapters.inspector import DiffInspector
from randi.domain.fingerprints import (
    DEFAULT_MIN_HITS,
    DEFAULT_SHINGLE_SIZE,
    VaultFingerprints,
    build_vault_fingerprints,
    leak_substrings_in_output,
)
from randi.domain.models import Policy, TamperCode, TamperFinding

scenarios("shingle_calibration.feature")

_HMAC_HEX = re.compile(r"\b[0-9a-f]{64}\b")


@dataclass
class World:
    fingerprints: VaultFingerprints | None = None
    findings: tuple[TamperFinding, ...] | None = None
    reports: tuple[CalibrationReport, ...] = ()


@pytest.fixture
def world() -> World:
    return World()


@given("calibrated vault fingerprints from the synthetic holdout")
def calibrated_fps(world: World) -> None:
    world.fingerprints = build_vault_fingerprints(
        holdout_records(),
        CALIBRATION_HMAC_KEY,
        shingle_size=DEFAULT_SHINGLE_SIZE,
        min_hits=DEFAULT_MIN_HITS,
    )


@given("the synthetic shingle calibration corpus")
def corpus_ready(world: World) -> None:
    assert holdout_records()
    assert candidate_documents()


@when("the inspector inspects standard engineering boilerplate")
def inspect_boilerplate(world: World) -> None:
    boiler = next(doc for doc in candidate_documents() if doc.category == "boilerplate")
    world.findings = _inspect(boiler.text, world.fingerprints)


@when("the inspector inspects a verbatim holdout copy")
def inspect_copy(world: World) -> None:
    copy = next(doc for doc in candidate_documents() if doc.category == "verbatim")
    world.findings = _inspect(copy.text, world.fingerprints)


@when(
    parsers.parse(
        "the inspector inspects a holdout copy with variation selector {codepoint}"
    )
)
def inspect_copy_with_variation_selector(world: World, codepoint: str) -> None:
    copy = next(doc for doc in candidate_documents() if doc.category == "verbatim")
    mark = chr(int(codepoint.strip().removeprefix("U+"), 16))
    world.findings = _inspect(mark.join(copy.text), world.fingerprints)


@when("the calibration sweep runs twice")
def sweep_twice(world: World) -> None:
    world.reports = (run_calibration(), run_calibration())


@then("there is no VAULT_FINGERPRINT block finding")
def no_block(world: World) -> None:
    assert world.findings is not None
    assert not any(
        finding.code == TamperCode.VAULT_FINGERPRINT and finding.severity == "block"
        for finding in world.findings
    )


@then("there is a VAULT_FINGERPRINT block finding")
def has_block(world: World) -> None:
    assert world.findings is not None
    assert any(
        finding.code == TamperCode.VAULT_FINGERPRINT and finding.severity == "block"
        for finding in world.findings
    )


@then("inspector findings contain no holdout plaintext")
def findings_zero_leak(world: World) -> None:
    assert world.findings is not None
    blob = " ".join(finding.message for finding in world.findings)
    assert not leak_substrings_in_output(leak_needles(), blob)


@then("the two sweep reports are identical")
def reports_match(world: World) -> None:
    assert len(world.reports) == 2
    assert world.reports[0].public_json() == world.reports[1].public_json()
    assert world.reports[0].markdown_table() == world.reports[1].markdown_table()


@then("the reports contain no holdout plaintext")
def reports_no_plaintext(world: World) -> None:
    blob = "".join(
        report.public_json() + report.markdown_table() for report in world.reports
    )
    assert not leak_substrings_in_output(leak_needles(), blob)


@then("the reports contain no HMAC digests")
def reports_no_hmac(world: World) -> None:
    blob = "".join(
        report.public_json() + report.markdown_table() for report in world.reports
    )
    assert _HMAC_HEX.search(blob) is None


def _inspect(
    text: str, fingerprints: VaultFingerprints | None
) -> tuple[TamperFinding, ...]:
    assert fingerprints is not None
    return DiffInspector(
        policy=Policy(n_resamples=21, min_cases=30),
        changed_contents={"prompts/extractor.txt": text},
        fingerprints=fingerprints,
        hmac_key=CALIBRATION_HMAC_KEY,
    ).inspect()
