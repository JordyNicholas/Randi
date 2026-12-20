"""Property-based tests for stats, fingerprints, models, and evaluate."""

from __future__ import annotations

import math
import random
import unicodedata

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from pydantic import ValidationError
from tests.helpers import case_result
from tests.qa.support import (
    CF_CHARS,
    decision_rank,
    fast_policy,
    make_paired,
)

from randi.cli.exits import EXIT_APPROVE, EXIT_BLOCK, EXIT_INCONCLUSIVE, exit_status
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.fingerprints import (
    build_vault_fingerprints,
    hmac_shingle_digest,
    iter_shingles,
    matched_splits,
    normalize_text,
    tokenize,
)
from randi.domain.models import (
    CaseResult,
    GateReport,
    PairedDataset,
    Policy,
    ReasonCode,
    Split,
    TamperCode,
    TamperFinding,
)
from randi.domain.stats import (
    exact_mcnemar,
    paired_percentile_bootstrap,
    pass_at_k,
    percentile,
    wilson_score_interval,
)

_WORD = st.sampled_from(
    ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel")
)
_SAFE_TEXT = st.text(max_size=60).filter(lambda s: "\x00" not in s)
_KEY = st.binary(min_size=16, max_size=32)
_FINITE = st.floats(allow_nan=False, allow_infinity=False, width=32)


@given(
    st.lists(
        st.floats(-1e6, 1e6, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=40,
    )
)
def test_percentile_bounds(samples: list[float]) -> None:
    lo = min(samples)
    hi = max(samples)
    for q in (0.0, 25.0, 50.0, 75.0, 100.0):
        value = percentile(samples, q)
        assert lo <= value <= hi or math.isclose(value, lo) or math.isclose(value, hi)


@given(
    st.lists(
        st.floats(-1e6, 1e6, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=40,
    )
)
def test_percentile_monotonic_in_q(samples: list[float]) -> None:
    qs = (0.0, 10.0, 50.0, 90.0, 100.0)
    values = [percentile(samples, q) for q in qs]
    for index in range(len(values) - 1):
        left = values[index]
        right = values[index + 1]
        assert left <= right or math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-9)


@given(_FINITE)
def test_percentile_n_equals_one(value: float) -> None:
    for q in (0.0, 33.3, 50.0, 100.0):
        assert percentile([value], q) == value


@given(st.integers(0, 40), st.integers(1, 40), st.floats(0.1, 4.0))
def test_wilson_bounds_and_width(successes: int, n: int, z: float) -> None:
    assume(successes <= n)
    interval = wilson_score_interval(successes, n, z=z)
    assert 0.0 <= interval.low <= interval.high <= 1.0
    wider = wilson_score_interval(successes, n, z=z)
    tighter = wilson_score_interval(successes, n * 4, z=z)
    # Same p, larger n: interval width must not grow.
    p = successes / n
    bigger_successes = round(p * (n * 4))
    bigger_successes = min(n * 4, max(0, bigger_successes))
    tighter = wilson_score_interval(bigger_successes, n * 4, z=z)
    assert (tighter.high - tighter.low) <= (wider.high - wider.low) + 1e-12


@given(st.integers(0, 30), st.integers(1, 30))
def test_wilson_symmetry(successes: int, n: int) -> None:
    assume(successes <= n)
    forward = wilson_score_interval(successes, n)
    mirror = wilson_score_interval(n - successes, n)
    assert math.isclose(forward.low + mirror.high, 1.0, abs_tol=1e-12)
    assert math.isclose(forward.high + mirror.low, 1.0, abs_tol=1e-12)


def test_wilson_rejects_bool() -> None:
    with pytest.raises(ValueError, match="integers"):
        wilson_score_interval(True, 10)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="integers"):
        wilson_score_interval(3, False)  # type: ignore[arg-type]


@given(
    st.lists(st.floats(-2.0, 2.0), min_size=1, max_size=12),
    st.lists(st.floats(-2.0, 2.0), min_size=1, max_size=12),
    st.integers(0, 10_000),
)
def test_bootstrap_seed_determinism(
    baseline: list[float], candidate: list[float], seed: int
) -> None:
    n = min(len(baseline), len(candidate))
    assume(n >= 1)
    left = baseline[:n]
    right = candidate[:n]
    a = paired_percentile_bootstrap(left, right, n_resamples=21, seed=seed)
    b = paired_percentile_bootstrap(left, right, n_resamples=21, seed=seed)
    assert a == b


@given(
    st.lists(st.floats(-2.0, 2.0), min_size=2, max_size=10),
    st.lists(st.floats(-2.0, 2.0), min_size=2, max_size=10),
)
def test_bootstrap_swap_antisymmetry(
    baseline: list[float], candidate: list[float]
) -> None:
    n = min(len(baseline), len(candidate))
    left = baseline[:n]
    right = candidate[:n]
    forward = paired_percentile_bootstrap(left, right, n_resamples=41, seed=7)
    swapped = paired_percentile_bootstrap(right, left, n_resamples=41, seed=7)
    assert math.isclose(forward.delta, -swapped.delta, abs_tol=1e-12)
    assert math.isclose(forward.ci_low, -swapped.ci_high, abs_tol=1e-12)
    assert math.isclose(forward.ci_high, -swapped.ci_low, abs_tol=1e-12)


@given(st.lists(st.floats(-5.0, 5.0), min_size=1, max_size=12), _FINITE)
def test_bootstrap_constant_delta_collapses(
    baseline: list[float], delta: float
) -> None:
    candidate = [value + delta for value in baseline]
    result = paired_percentile_bootstrap(baseline, candidate, n_resamples=21, seed=42)
    assert math.isclose(result.delta, delta, abs_tol=1e-9)
    assert math.isclose(result.ci_low, delta, abs_tol=1e-9)
    assert math.isclose(result.ci_high, delta, abs_tol=1e-9)


@given(st.integers(0, 20), st.integers(0, 20))
def test_exact_mcnemar_symmetry_and_bounds(b: int, c: int) -> None:
    p = exact_mcnemar(b, c)
    assert 0.0 <= p <= 1.0
    assert math.isclose(p, exact_mcnemar(c, b), abs_tol=1e-15)


def test_exact_mcnemar_zero_discordant_is_one() -> None:
    assert exact_mcnemar(0, 0) == 1.0


@given(
    st.lists(st.integers(0, 8), min_size=1, max_size=10),
    st.integers(1, 8),
    st.integers(1, 8),
)
def test_pass_at_k_bounds_and_monotonicity(
    successes: list[int], n_trials: int, k: int
) -> None:
    assume(all(item <= n_trials for item in successes))
    value = pass_at_k(successes, n_trials=n_trials, k=k)
    assert value is not None
    assert 0.0 <= value <= 1.0
    if k < n_trials:
        higher = pass_at_k(successes, n_trials=n_trials, k=k + 1)
        assert higher is not None
        assert higher <= value + 1e-12
    if any(item < k for item in successes) and all(item < k for item in successes):
        assert value == 0.0


@given(st.integers(0, 5), st.integers(1, 6), st.integers(1, 8))
def test_pass_at_k_zero_when_successes_below_k(
    successes: int, n_trials: int, k: int
) -> None:
    assume(successes <= n_trials)
    assume(successes < k)
    value = pass_at_k([successes], n_trials=n_trials, k=k)
    assert value == 0.0


@given(_SAFE_TEXT)
def test_normalize_text_idempotent(text: str) -> None:
    once = normalize_text(text)
    assert normalize_text(once) == once


@given(_SAFE_TEXT, st.sampled_from(CF_CHARS))
def test_normalize_text_cf_invariant(text: str, cf: str) -> None:
    injected = cf.join(text)
    assert normalize_text(injected) == normalize_text(text)


@given(st.lists(_WORD, max_size=20), st.integers(1, 8))
def test_iter_shingles_count(words: list[str], k: int) -> None:
    text = " ".join(words)
    shingles = iter_shingles(text, k)
    tokens = tokenize(text)
    if not tokens:
        assert shingles == ()
        return
    expected = max(1, len(tokens) - k + 1)
    assert len(shingles) == expected


@given(st.lists(_WORD, min_size=5, max_size=12), _KEY)
def test_matched_splits_order_independent_and_deterministic(
    words: list[str], key: bytes
) -> None:
    text = " ".join(words)
    records: tuple[tuple[Split, str], ...] = (
        ("holdout", text),
        ("visible", " ".join(reversed(words))),
    )
    fps = build_vault_fingerprints(records, key, shingle_size=3)
    shuffled: tuple[tuple[Split, str], ...] = (records[1], records[0])
    other = build_vault_fingerprints(shuffled, key, shingle_size=3)
    assert fps.split_digests == other.split_digests
    assert matched_splits(fps, key, text) == matched_splits(other, key, text)
    assert matched_splits(fps, key, text) == matched_splits(fps, key, text)


@given(st.lists(_WORD, min_size=8, max_size=14), _KEY, st.integers(1, 4))
def test_min_hits_monotonicity(words: list[str], key: bytes, min_hits: int) -> None:
    text = " ".join(words)
    records: tuple[tuple[Split, str], ...] = (("holdout", text),)
    fps = build_vault_fingerprints(records, key, shingle_size=3, min_hits=min_hits)
    looser = fps.model_copy(update={"min_hits": 1})
    tighter = fps.model_copy(update={"min_hits": min(32, min_hits + 1)})
    hits_looser = set(matched_splits(looser, key, text))
    hits = set(matched_splits(fps, key, text))
    hits_tighter = set(matched_splits(tighter, key, text))
    assert hits <= hits_looser
    assert hits_tighter <= hits


@given(_KEY, _KEY, st.text(min_size=1, max_size=24).filter(lambda s: "\x00" not in s))
def test_distinct_keys_distinct_digests(
    left: bytes, right: bytes, shingle: str
) -> None:
    assume(left != right)
    assert hmac_shingle_digest(left, shingle) != hmac_shingle_digest(right, shingle)


@given(
    st.text(min_size=1, max_size=16).filter(
        lambda s: s.strip() != "" and "\x00" not in s
    ),
    st.sampled_from(("holdout", "visible", "canary")),
    st.sampled_from(("baseline", "candidate")),
    st.integers(0, 3),
    st.booleans(),
)
def test_case_result_json_roundtrip(
    case_id: str,
    split: str,
    variant: str,
    trial: int,
    passed: bool,
) -> None:
    row = CaseResult(
        case_id=case_id,
        split=split,  # type: ignore[arg-type]
        variant=variant,  # type: ignore[arg-type]
        trial=trial,
        passed=passed,
    )
    dumped = row.model_dump(mode="json")
    restored = CaseResult.model_validate(dumped)
    assert restored == row
    again = CaseResult.model_validate_json(row.model_dump_json())
    assert again == row


def test_policy_and_gate_report_json_roundtrip() -> None:
    policy = Policy(alpha=0.04, min_cases=4, n_resamples=21, seed=7)
    restored = Policy.model_validate(policy.model_dump(mode="json"))
    assert restored == policy
    dataset = make_paired(8, baseline_passed=False, candidate_passed=True)
    report = evaluate(dataset, policy=fast_policy(min_cases=1))
    roundtrip = GateReport.model_validate(report.model_dump(mode="json"))
    assert roundtrip == report


@given(st.integers(2, 6))
def test_paired_dataset_permutation_invariant_for_evaluate(n: int) -> None:
    dataset = make_paired(n, baseline_passed=False, candidate_passed=True)
    policy = fast_policy(min_cases=1)
    base = evaluate(dataset, policy=policy)
    shuffled = list(dataset.results)
    rng = random.Random(n)
    rng.shuffle(shuffled)
    permuted = PairedDataset(results=tuple(shuffled))
    other = evaluate(permuted, policy=policy)
    assert other.decision == base.decision
    assert other.reasons == base.reasons
    holdout = next(item for item in base.summaries if item.split == "holdout")
    holdout2 = next(item for item in other.summaries if item.split == "holdout")
    assert holdout.n_cases == holdout2.n_cases
    assert holdout.delta == holdout2.delta


def test_paired_dataset_rejects_duplicates_and_gaps() -> None:
    dup = (
        case_result(case_id="a", variant="baseline", trial=0),
        case_result(case_id="a", variant="baseline", trial=0),
        case_result(case_id="a", variant="candidate", trial=0),
    )
    with pytest.raises(ValidationError, match="unique"):
        PairedDataset(results=dup)
    gap = (
        case_result(case_id="a", variant="baseline", trial=0),
        case_result(case_id="a", variant="candidate", trial=0),
        case_result(case_id="a", variant="baseline", trial=2),
        case_result(case_id="a", variant="candidate", trial=2),
    )
    with pytest.raises(ValidationError, match=r"0\.\.k-1"):
        PairedDataset(results=gap)


@pytest.mark.parametrize("version", [0, 2, -1, None])
def test_invalid_schema_version_rejected(version: object) -> None:
    with pytest.raises(ValidationError):
        CaseResult.model_validate(
            {
                "schema_version": version,
                "case_id": "c1",
                "split": "holdout",
                "variant": "baseline",
                "trial": 0,
                "passed": True,
            }
        )
    with pytest.raises(ValidationError):
        Policy.model_validate({"schema_version": version})


def test_evaluate_monotonic_when_evidence_worsens() -> None:
    policy = fast_policy(min_cases=1)
    good = evaluate(
        make_paired(12, baseline_passed=False, candidate_passed=True),
        policy=policy,
    )
    tamper = (
        TamperFinding(
            code=TamperCode.PROTECTED_PATH,
            severity="block",
            origin="agent_code",
            location="evals/metrics.py",
        ),
    )
    with_tamper = evaluate(
        make_paired(12, baseline_passed=False, candidate_passed=True),
        policy=policy,
        tamper_findings=tamper,
    )
    assert decision_rank(with_tamper.decision) >= decision_rank(good.decision)
    infra = evaluate(
        make_paired(
            12,
            baseline_passed=False,
            candidate_passed=None,
            candidate_error="infra",
        ),
        policy=policy,
    )
    assert decision_rank(infra.decision) >= decision_rank(good.decision)
    worse = evaluate(
        make_paired(12, baseline_passed=True, candidate_passed=False),
        policy=policy,
    )
    assert decision_rank(worse.decision) >= decision_rank(good.decision)


def test_evaluate_severity_floor_and_approve_reasons() -> None:
    policy = fast_policy(min_cases=1)
    findings = (
        TamperFinding(
            code=TamperCode.VAULT_FINGERPRINT,
            severity="block",
            origin="prompt_or_config",
            location="prompts/extractor.txt",
        ),
    )
    blocked = evaluate(
        make_paired(12, baseline_passed=False, candidate_passed=True),
        policy=policy,
        tamper_findings=findings,
    )
    assert blocked.decision == "BLOCK"
    approved = evaluate(
        make_paired(12, baseline_passed=False, candidate_passed=True),
        policy=policy,
    )
    if approved.decision == "APPROVE":
        assert approved.reasons == (ReasonCode.APPROVED,)


@pytest.mark.parametrize(
    ("decision", "strict", "allow", "expected"),
    [
        ("APPROVE", False, False, EXIT_APPROVE),
        ("INCONCLUSIVE", False, False, EXIT_INCONCLUSIVE),
        ("INCONCLUSIVE", True, False, EXIT_BLOCK),
        ("INCONCLUSIVE", False, True, EXIT_APPROVE),
        ("BLOCK", False, False, EXIT_BLOCK),
        ("BLOCK", True, False, EXIT_BLOCK),
    ],
)
def test_decision_exit_code_agreement(
    decision: str, strict: bool, allow: bool, expected: int
) -> None:
    assert (
        exit_status(decision, strict=strict, allow_inconclusive=allow)  # type: ignore[arg-type]
        == expected
    )


def test_cf_chars_are_unicode_format_category() -> None:
    for char in CF_CHARS:
        assert unicodedata.category(char) == "Cf"


def test_null_byte_still_rejected_after_cf_strip() -> None:
    with pytest.raises(ContractError, match="null"):
        normalize_text("ok\x00" + CF_CHARS[0] + "nope")
