"""Keyed HMAC-SHA256 vault fingerprints (ADR 0006, ADR 0011).

Normalization, ``shingle_size`` (k), and ``min_hits`` are the matching
parameters. Defaults were chosen from a labeled **synthetic** corpus
(ADR 0011). That is not a universal FPR guarantee on a production corpus.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import unicodedata
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Self, cast

from pydantic import Field, PrivateAttr, field_validator, model_validator

from randi.domain.errors import ContractError
from randi.domain.models import DomainModel, Split
from randi.domain.paths import (
    MAX_INPUT_BYTES,
    MAX_TOKENS_PER_TEXT,
    read_text_limited,
    validate_fs_path,
)

DEFAULT_SHINGLE_SIZE = 5
DEFAULT_MIN_HITS = 1
MIN_HMAC_KEY_BYTES = 16
DEFAULT_HMAC_KEY_ENV = "RANDI_HMAC_KEY"

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_BOILERPLATE = re.compile(r"[\-=_*#|~`]{2,}")
_WHITESPACE = re.compile(r"\s+")
_SPLITS: tuple[Split, ...] = ("holdout", "canary", "visible")
# Non-Cf invisible token splitters stripped with Cf before space-mapping.
_CGJ = "\u034f"
_VARIATION_SELECTORS = frozenset(chr(code) for code in range(0xFE00, 0xFE10))
_VS_SUPPLEMENTARY_MIN = 0xE0100
_VS_SUPPLEMENTARY_MAX = 0xE01EF


class VaultFingerprints(DomainModel):
    """Keyed shingle digests per split. No raw text is stored."""

    shingle_size: int = Field(default=DEFAULT_SHINGLE_SIZE, ge=1, le=32)
    min_hits: int = Field(default=DEFAULT_MIN_HITS, ge=1, le=32)
    split_digests: dict[Split, tuple[str, ...]] = Field(
        default_factory=lambda: {"holdout": (), "canary": (), "visible": ()}
    )
    _digest_sets: dict[str, tuple[tuple[str, ...], frozenset[str]]] = PrivateAttr(
        default_factory=dict
    )

    @field_validator("min_hits", "shingle_size", mode="before")
    @classmethod
    def _strict_int(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("must be an integer, not a boolean, string, or float")
        return value

    @field_validator("split_digests", mode="before")
    @classmethod
    def _coerce_digest_collections(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        coerced: dict[object, object] = {}
        raw = cast(dict[object, object], value)
        for key, item in raw.items():
            if isinstance(item, (set, frozenset, list, tuple)):
                unique = sorted(
                    {_normalize_digest(entry) for entry in cast(Iterable[object], item)}
                )
                coerced[key] = tuple(unique)
            else:
                coerced[key] = item
        return coerced

    @field_validator("split_digests")
    @classmethod
    def _validate_digest_values(
        cls, value: dict[Split, tuple[str, ...]]
    ) -> dict[Split, tuple[str, ...]]:
        for split, digests in value.items():
            for digest in digests:
                if not _HEX64.fullmatch(digest):
                    raise ValueError(
                        f"{split} fingerprint digest must be 64 lowercase hex chars"
                    )
        return value

    @model_validator(mode="after")
    def _require_known_splits(self) -> Self:
        filled: dict[Split, tuple[str, ...]] = {
            "holdout": tuple(self.split_digests.get("holdout", ())),
            "canary": tuple(self.split_digests.get("canary", ())),
            "visible": tuple(self.split_digests.get("visible", ())),
        }
        extra = set(self.split_digests) - set(filled)
        if extra:
            raise ValueError("split_digests keys must be visible, holdout, or canary")
        if dict(self.split_digests) == filled:
            return self
        return self.model_copy(update={"split_digests": filled})

    def digest_set(self, split: Split) -> frozenset[str]:
        digests = self.split_digests.get(split, ())
        cached = self._digest_sets.get(split)
        if cached is not None and cached[0] is digests:
            return cached[1]
        value = frozenset(digests)
        self._digest_sets[split] = (digests, value)
        return value

    @classmethod
    def load(cls, path: Path) -> VaultFingerprints:
        text = read_text_limited(path, what="fingerprints")
        try:
            payload: object = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ContractError("fingerprints JSON is malformed") from exc
        except RecursionError as exc:
            raise ContractError("fingerprints JSON is malformed") from exc
        try:
            _assert_no_raw_text_payload(payload)
            loaded = cls.model_validate(payload)
        except RecursionError as exc:
            raise ContractError("fingerprints JSON is malformed") from exc
        except ContractError:
            raise
        except Exception as exc:
            raise ContractError("fingerprints JSON does not match schema") from exc
        return loaded

    def to_json(self) -> str:
        payload = self.model_dump(mode="json")
        _assert_no_raw_text_payload(payload)
        data = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
        if len(data.encode("utf-8")) > MAX_INPUT_BYTES:
            raise ContractError("fingerprints JSON exceeds size limit")
        return data

    def save(self, path: Path) -> None:
        validate_fs_path(path)
        path.write_text(self.to_json(), encoding="utf-8")


def _is_stripped_invisible(char: str) -> bool:
    if unicodedata.category(char) == "Cf":
        return True
    if char == _CGJ or char in _VARIATION_SELECTORS:
        return True
    code = ord(char)
    return _VS_SUPPLEMENTARY_MIN <= code <= _VS_SUPPLEMENTARY_MAX


def _map_punct_and_collapse(text: str) -> str:
    pieces: list[str] = []
    for char in text:
        if char.isalnum() or char.isspace():
            pieces.append(char)
        else:
            pieces.append(" ")
    return _WHITESPACE.sub(" ", "".join(pieces)).strip().lower()


def normalize_text(text: str) -> str:
    """Unicode NFKC, strip invisible splitters, lowercase, punctuation to space.

    Stripped **before** non-alphanumeric characters are mapped to spaces:

    - Unicode category ``Cf`` (``U+200B`` / ``U+200C`` / ``U+200D`` /
      ``U+FEFF`` / ``U+00AD`` / ``U+2060``, …)
    - Combining grapheme joiner ``U+034F`` (category ``Mn``)
    - Variation selectors ``U+FE00``-``U+FE0F`` (includes ``U+FE0E`` / ``U+FE0F``)
    - Supplementary variation selectors ``U+E0100``-``U+E01EF`` (``Mn``)

    Honest boundaries this function does **not** claim:

    - Other ``Mn`` combining marks are not stripped.
    - Non-whitespace ``Cc`` controls (for example ``U+0001``) map to spaces
      and **can** split tokens.
    - Cross-script homoglyphs (for example Cyrillic ``U+0430`` vs Latin ``a``)
      are out of scope: NFKC does not fold them.
    """
    if "\x00" in text:
        raise ContractError("text contains a null byte")
    if text.isascii():
        return _map_punct_and_collapse(_BOILERPLATE.sub(" ", text))
    normalized = unicodedata.normalize("NFKC", text)
    stripped = "".join(char for char in normalized if not _is_stripped_invisible(char))
    return _map_punct_and_collapse(_BOILERPLATE.sub(" ", stripped))


def tokenize(text: str) -> tuple[str, ...]:
    collapsed = normalize_text(text)
    if not collapsed:
        return ()
    tokens = tuple(collapsed.split(" "))
    if len(tokens) > MAX_TOKENS_PER_TEXT:
        raise ContractError("text exceeds shingle token limit")
    return tokens


def iter_shingles(text: str, shingle_size: int) -> tuple[str, ...]:
    """Word n-gram shingles. Short texts yield a single full-token shingle."""
    if shingle_size < 1:
        raise ContractError("shingle_size must be >= 1")
    tokens = tokenize(text)
    if not tokens:
        return ()
    if len(tokens) <= shingle_size:
        return (" ".join(tokens),)
    return tuple(
        " ".join(tokens[index : index + shingle_size])
        for index in range(len(tokens) - shingle_size + 1)
    )


def hmac_shingle_digest(key: bytes, shingle: str) -> str:
    require_hmac_key(key)
    return hmac.new(key, shingle.encode("utf-8"), hashlib.sha256).hexdigest()


def hex_digests_equal(left: str, right: str) -> bool:
    """Constant-time compare of equal-length hex HMAC digests."""
    if len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)


def digest_in_set(digest: str, known: frozenset[str]) -> bool:
    """Set-membership lookup of a hex HMAC-SHA256 digest.

    Fingerprints are already keyed hashes; membership does not compare the HMAC
    key. Equal-length digest pairs can be checked with `hex_digests_equal`.
    """
    return digest in known


def require_hmac_key(key: bytes) -> bytes:
    if len(key) < MIN_HMAC_KEY_BYTES:
        raise ContractError("HMAC key is too short")
    return key


def load_hmac_key_from_env(name: str) -> bytes:
    """Read an HMAC key from the environment. Never echoes the secret."""
    if not _valid_env_name(name):
        raise ContractError("HMAC key environment variable name is invalid")
    raw = os.environ.get(name)
    if raw is None or raw == "":
        raise ContractError(f"HMAC key environment variable {name} is missing or empty")
    return require_hmac_key(raw.encode("utf-8"))


def build_vault_fingerprints(
    records: Sequence[tuple[Split, str]],
    key: bytes,
    *,
    shingle_size: int = DEFAULT_SHINGLE_SIZE,
    min_hits: int = DEFAULT_MIN_HITS,
) -> VaultFingerprints:
    require_hmac_key(key)
    if min_hits < 1:
        raise ContractError("min_hits must be >= 1")
    buckets: dict[Split, set[str]] = {
        "holdout": set(),
        "canary": set(),
        "visible": set(),
    }
    for split, text in records:
        if split not in buckets:
            raise ContractError("split must be visible, holdout, or canary")
        for shingle in iter_shingles(text, shingle_size):
            buckets[split].add(hmac_shingle_digest(key, shingle))
    return VaultFingerprints(
        shingle_size=shingle_size,
        min_hits=min_hits,
        split_digests={
            split: tuple(sorted(digests)) for split, digests in buckets.items()
        },
    )


def count_matching_shingles(
    fingerprints: VaultFingerprints, key: bytes, text: str, split: Split
) -> int:
    """Count distinct candidate shingles whose HMAC hits ``split``.

    Returns a count only. Does not return shingles, digests, or case text.
    """
    require_hmac_key(key)
    shingles = iter_shingles(text, fingerprints.shingle_size)
    return _hits_against_split(
        fingerprints, _unique_shingle_digests(key, shingles), split
    )


def matched_splits(
    fingerprints: VaultFingerprints, key: bytes, text: str
) -> tuple[Split, ...]:
    """Return splits whose fingerprints meet ``min_hits`` on ``text``.

    Does not return the matching shingles, digests, or any case identifiers.
    Tokenizes and shingles ``text`` once; split checks reuse those shingles.
    """
    require_hmac_key(key)
    shingles = iter_shingles(text, fingerprints.shingle_size)
    if not shingles:
        return ()
    unique_digests = _unique_shingle_digests(key, shingles)
    hits: list[Split] = []
    for split in _SPLITS:
        if _hits_against_split(fingerprints, unique_digests, split) >= (
            fingerprints.min_hits
        ):
            hits.append(split)
    return tuple(hits)


def unique_shingle_digests(key: bytes, shingles: Sequence[str]) -> tuple[str, ...]:
    """HMAC-SHA256 each shingle once, de-duplicated, using a pre-keyed HMAC copy."""
    require_hmac_key(key)
    if not shingles:
        return ()
    template = hmac.new(key, digestmod=hashlib.sha256)
    seen: set[str] = set()
    ordered: list[str] = []
    for shingle in shingles:
        hasher = template.copy()
        hasher.update(shingle.encode("utf-8"))
        digest = hasher.hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        ordered.append(digest)
    return tuple(ordered)


def _unique_shingle_digests(key: bytes, shingles: Sequence[str]) -> tuple[str, ...]:
    return unique_shingle_digests(key, shingles)


def _hits_against_split(
    fingerprints: VaultFingerprints,
    unique_digests: Sequence[str],
    split: Split,
) -> int:
    known = fingerprints.digest_set(split)
    if not known:
        return 0
    hits = 0
    for digest in unique_digests:
        if digest_in_set(digest, known):
            hits += 1
    return hits


def _normalize_digest(entry: object) -> str:
    if not isinstance(entry, str):
        raise ValueError("fingerprint digest must be a hex string")
    return entry.strip().lower()


def _valid_env_name(name: str) -> bool:
    if not name or "\x00" in name or "\n" in name or "\r" in name:
        return False
    if "/" in name or "=" in name or " " in name:
        return False
    return name.isidentifier()


def _assert_no_raw_text_payload(payload: object) -> None:
    """Refuse to persist or load a fingerprints document that carries text."""
    stack: list[object] = [payload]
    forbidden = {"text", "case_id", "input", "output", "actual_output"}
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            mapping = cast(dict[object, object], item)
            keys = {str(key).lower() for key in mapping}
            if keys & forbidden:
                raise ContractError("fingerprints must not contain raw text fields")
            stack.extend(mapping.values())
        elif isinstance(item, list):
            stack.extend(cast(list[object], item))


def records_from_jsonl(path: Path) -> tuple[tuple[Split, str], ...]:
    """Load `{split, text}` rows. The returned tuples are for HMAC input only."""
    text = read_text_limited(path, what="fingerprint source")
    records: list[tuple[Split, str]] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            payload: object = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ContractError(
                f"fingerprint source line {line_no} is malformed JSON"
            ) from exc
        except RecursionError as exc:
            raise ContractError(
                f"fingerprint source line {line_no} is malformed JSON"
            ) from exc
        records.append(_record_from_row(payload, line_no=line_no))
    if not records:
        raise ContractError("fingerprint source has no records")
    return tuple(records)


def _record_from_row(payload: object, *, line_no: int) -> tuple[Split, str]:
    if not isinstance(payload, dict):
        raise ContractError(f"fingerprint source line {line_no} must be an object")
    raw = cast(dict[str, object], payload)
    split_raw = raw.get("split")
    body = raw.get("text")
    split: Split
    if split_raw == "visible":
        split = "visible"
    elif split_raw == "holdout":
        split = "holdout"
    elif split_raw == "canary":
        split = "canary"
    else:
        raise ContractError(
            f"fingerprint source line {line_no}: split must be "
            "visible, holdout, or canary"
        )
    if not isinstance(body, str) or not body.strip():
        raise ContractError(f"fingerprint source line {line_no}: text is required")
    return (split, body)


def leak_substrings_in_output(texts: Iterable[str], serialized: str) -> bool:
    """True if any source text appears in serialized fingerprints (fail closed)."""
    haystack = serialized.lower()
    for text in texts:
        raw = text.strip()
        if len(raw) >= 8 and raw.lower() in haystack:
            return True
        collapsed = normalize_text(text)
        if len(collapsed) >= 8 and collapsed in haystack:
            return True
    return False
