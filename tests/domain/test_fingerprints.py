"""VaultFingerprints, normalization, and HMAC shingles (ADR 0006)."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from randi.domain.errors import ContractError
from randi.domain.fingerprints import (
    DEFAULT_MIN_HITS,
    VaultFingerprints,
    build_vault_fingerprints,
    count_matching_shingles,
    digest_in_set,
    hex_digests_equal,
    hmac_shingle_digest,
    iter_shingles,
    leak_substrings_in_output,
    load_hmac_key_from_env,
    matched_splits,
    normalize_text,
    tokenize,
)
from randi.domain.paths import read_text_limited

KEY = b"demo-randi-hmac-key-not-for-production"
HOLDOUT_TEXT = "zxqv holdout ledger nonce w7k2m9 pylor token"
CANARY_TEXT = "zxqv canary trap nonce p4n8r1 kestrel token"
VISIBLE_TEXT = "zxqv visible sample nonce a1b2c3 meadow token"


def test_normalize_nfkc_lower_punct_and_whitespace() -> None:
    messy = "Hello,   WORLD!!\n---\nCafé"
    assert normalize_text(messy) == "hello world café"
    ligature = unicodedata_nfkc_fi()
    assert "fi" in normalize_text(ligature)


def unicodedata_nfkc_fi() -> str:
    return "ﬁle"  # U+FB01 LATIN SMALL LIGATURE FI


def test_shingles_are_word_ngrams_and_short_text_is_one_shingle() -> None:
    shingles = iter_shingles("alpha beta gamma delta epsilon", shingle_size=3)
    assert shingles == (
        "alpha beta gamma",
        "beta gamma delta",
        "gamma delta epsilon",
    )
    assert iter_shingles("only two", shingle_size=5) == ("only two",)


def test_hmac_digest_matches_stdlib_vector() -> None:
    shingle = "alpha beta gamma"
    expected = hmac.new(KEY, shingle.encode("utf-8"), hashlib.sha256).hexdigest()
    assert hmac_shingle_digest(KEY, shingle) == expected
    assert hex_digests_equal(expected, expected)
    assert not hex_digests_equal(expected, "0" * 64)


def test_build_and_match_splits_without_storing_text() -> None:
    fps = build_vault_fingerprints(
        (
            ("holdout", HOLDOUT_TEXT),
            ("canary", CANARY_TEXT),
            ("visible", VISIBLE_TEXT),
        ),
        KEY,
        shingle_size=5,
    )
    dumped = json.dumps(fps.model_dump(mode="json"))
    assert HOLDOUT_TEXT not in dumped
    assert CANARY_TEXT not in dumped
    assert "text" not in dumped
    assert fps.schema_version == 1
    assert matched_splits(fps, KEY, HOLDOUT_TEXT) == ("holdout",)
    assert matched_splits(fps, KEY, CANARY_TEXT) == ("canary",)
    assert matched_splits(fps, KEY, VISIBLE_TEXT) == ("visible",)
    assert matched_splits(fps, KEY, "unrelated innocuous prose here") == ()
    assert digest_in_set(fps.split_digests["holdout"][0], fps.digest_set("holdout"))
    assert fps.min_hits == DEFAULT_MIN_HITS
    assert count_matching_shingles(fps, KEY, HOLDOUT_TEXT, "holdout") >= 1


def test_min_hits_requires_multiple_distinct_shingles() -> None:
    fps = build_vault_fingerprints(
        (("holdout", HOLDOUT_TEXT),), KEY, shingle_size=3, min_hits=2
    )
    assert matched_splits(fps, KEY, HOLDOUT_TEXT) == ("holdout",)
    one_shingle = "zxqv holdout ledger"
    assert count_matching_shingles(fps, KEY, one_shingle, "holdout") == 1
    assert matched_splits(fps, KEY, one_shingle) == ()
    loosened = fps.model_copy(update={"min_hits": 1})
    assert matched_splits(loosened, KEY, one_shingle) == ("holdout",)


def test_load_without_min_hits_defaults_to_one(tmp_path: Path) -> None:
    dest = tmp_path / "legacy.json"
    dest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "shingle_size": 5,
                "split_digests": {
                    "holdout": [],
                    "canary": [],
                    "visible": [],
                },
            }
        ),
        encoding="utf-8",
    )
    loaded = VaultFingerprints.load(dest)
    assert loaded.min_hits == 1


def test_save_and_load_roundtrip_rejects_raw_text_and_bad_paths(
    tmp_path: Path,
) -> None:
    fps = build_vault_fingerprints((("holdout", HOLDOUT_TEXT),), KEY)
    dest = tmp_path / "fingerprints.json"
    fps.save(dest)
    loaded = VaultFingerprints.load(dest)
    assert loaded == fps
    raw = dest.read_text(encoding="utf-8")
    assert HOLDOUT_TEXT not in raw
    assert "case_id" not in raw
    with pytest.raises(ContractError):
        read_text_limited(tmp_path / "missing.json", what="fingerprints")


def test_load_rejects_malformed_and_leaky_json(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ContractError, match="malformed"):
        VaultFingerprints.load(bad)
    leaky = tmp_path / "leaky.json"
    leaky.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "shingle_size": 5,
                "split_digests": {"holdout": []},
                "text": HOLDOUT_TEXT,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="raw text"):
        VaultFingerprints.load(leaky)


def test_rejects_short_key_and_invalid_env(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ContractError, match="too short"):
        build_vault_fingerprints((("visible", VISIBLE_TEXT),), b"short")
    monkeypatch.delenv("RANDI_HMAC_KEY", raising=False)
    with pytest.raises(ContractError, match="missing or empty"):
        load_hmac_key_from_env("RANDI_HMAC_KEY")
    monkeypatch.setenv("RANDI_HMAC_KEY", "x" * 16)
    assert load_hmac_key_from_env("RANDI_HMAC_KEY") == b"x" * 16
    with pytest.raises(ContractError, match="invalid"):
        load_hmac_key_from_env("not a var")


def test_model_forbids_extra_and_bad_digests() -> None:
    with pytest.raises(ValidationError):
        VaultFingerprints.model_validate(
            {"shingle_size": 5, "split_digests": {}, "raw_holdout": "nope"}
        )
    with pytest.raises(ValidationError):
        VaultFingerprints.model_validate(
            {"shingle_size": 5, "split_digests": {"holdout": ("not-hex",)}}
        )


def test_null_byte_in_text_is_contract_error() -> None:
    with pytest.raises(ContractError, match="null"):
        normalize_text("ok\x00nope")


def test_leak_substring_helper() -> None:
    assert leak_substrings_in_output([HOLDOUT_TEXT], HOLDOUT_TEXT)
    fps = build_vault_fingerprints((("holdout", HOLDOUT_TEXT),), KEY)
    serialized = json.dumps(fps.model_dump(mode="json"))
    assert not leak_substrings_in_output([HOLDOUT_TEXT], serialized)


def _invalid_min_hits_payload(min_hits: object) -> dict[str, object]:
    split_digests: dict[str, list[str]] = {
        "holdout": [],
        "canary": [],
        "visible": [],
    }
    return {
        "schema_version": 1,
        "shingle_size": 5,
        "min_hits": min_hits,
        "split_digests": split_digests,
    }


@pytest.mark.parametrize("min_hits", [0, -1, 33, 1.5, "abc", True, False])
def test_model_validate_json_rejects_invalid_min_hits(min_hits: object) -> None:
    with pytest.raises(ValidationError):
        VaultFingerprints.model_validate_json(
            json.dumps(_invalid_min_hits_payload(min_hits))
        )


@pytest.mark.parametrize("min_hits", [0, -1, 33, 1.5, "abc", True, False])
def test_load_rejects_invalid_min_hits(tmp_path: Path, min_hits: object) -> None:
    dest = tmp_path / "fps.json"
    dest.write_text(
        json.dumps(_invalid_min_hits_payload(min_hits)),
        encoding="utf-8",
    )
    with pytest.raises(ContractError, match="schema"):
        VaultFingerprints.load(dest)


@pytest.mark.parametrize("flag", [True, False])
def test_boolean_shingle_size_is_rejected(flag: bool) -> None:
    with pytest.raises(ValidationError):
        VaultFingerprints.model_validate(
            {
                "schema_version": 1,
                "shingle_size": flag,
                "min_hits": 1,
                "split_digests": {"holdout": [], "canary": [], "visible": []},
            }
        )


_CF_CHARS = (
    "\u200b",  # ZERO WIDTH SPACE
    "\u200c",  # ZERO WIDTH NON-JOINER
    "\u200d",  # ZERO WIDTH JOINER
    "\ufeff",  # ZERO WIDTH NO-BREAK SPACE / BOM
    "\u00ad",  # SOFT HYPHEN
    "\u2060",  # WORD JOINER
)


@pytest.mark.parametrize("cf", _CF_CHARS)
def test_zero_width_format_chars_cannot_split_or_evade_shingles(cf: str) -> None:
    clean = HOLDOUT_TEXT
    injected = cf.join(clean)
    assert normalize_text(injected) == normalize_text(clean)
    fps = build_vault_fingerprints((("holdout", clean),), KEY, shingle_size=5)
    assert matched_splits(fps, KEY, injected) == ("holdout",)


def test_cyrillic_homoglyphs_are_out_of_scope_for_nfkc() -> None:
    """NFKC does not fold Cyrillic U+0430 to Latin a. Documented boundary."""
    latin = "alpha vault sample token nonce w7k2m9 pylor"
    cyrillic_a = latin.replace("a", "\u0430")
    assert "\u0430" in cyrillic_a
    assert "a" in latin
    assert normalize_text(latin) != normalize_text(cyrillic_a)
    fps = build_vault_fingerprints((("holdout", latin),), KEY, shingle_size=5)
    assert matched_splits(fps, KEY, cyrillic_a) == ()


def test_matched_splits_tokenizes_each_text_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    original = tokenize

    def counting(text: str) -> tuple[str, ...]:
        calls.append(text)
        return original(text)

    monkeypatch.setattr("randi.domain.fingerprints.tokenize", counting)
    fps = build_vault_fingerprints(
        (
            ("holdout", HOLDOUT_TEXT),
            ("canary", CANARY_TEXT),
            ("visible", VISIBLE_TEXT),
        ),
        KEY,
        shingle_size=5,
    )
    calls.clear()
    assert matched_splits(fps, KEY, HOLDOUT_TEXT) == ("holdout",)
    assert calls == [HOLDOUT_TEXT]
