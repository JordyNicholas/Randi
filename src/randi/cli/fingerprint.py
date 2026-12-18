"""`randi fingerprint` — build VaultFingerprints JSON from `{split, text}` JSONL."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from randi.domain.errors import ContractError
from randi.domain.fingerprints import (
    DEFAULT_HMAC_KEY_ENV,
    DEFAULT_SHINGLE_SIZE,
    build_vault_fingerprints,
    leak_substrings_in_output,
    load_hmac_key_from_env,
    records_from_jsonl,
)

FINGERPRINT_HELP = "Build keyed HMAC shingle fingerprints (no raw text in output)"
FINGERPRINT_DESCRIPTION = (
    "Read a JSONL file of {split, text} records and write a VaultFingerprints "
    "JSON document of HMAC-SHA256 shingle digests. The HMAC key is read from "
    "an environment variable (never from a CLI flag). Raw source text is not "
    "written to the output file. HMAC shingle false-positive rate on standard "
    "phrases has not been empirically calibrated on a production corpus."
)


def configure_fingerprint_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--input",
        required=True,
        help="JSONL of {split, text} records (split: visible|holdout|canary)",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Destination VaultFingerprints JSON path",
    )
    parser.add_argument(
        "--hmac-key-env",
        default=DEFAULT_HMAC_KEY_ENV,
        help=(
            "Environment variable holding the HMAC key "
            f"(default: {DEFAULT_HMAC_KEY_ENV}). Never pass the secret itself."
        ),
    )
    parser.add_argument(
        "--shingle-size",
        type=int,
        default=DEFAULT_SHINGLE_SIZE,
        help=f"Word n-gram size (default: {DEFAULT_SHINGLE_SIZE}; experimental)",
    )


def run_fingerprint(args: argparse.Namespace) -> int:
    try:
        key = load_hmac_key_from_env(args.hmac_key_env)
        records = records_from_jsonl(Path(args.input))
        fingerprints = build_vault_fingerprints(
            records, key, shingle_size=args.shingle_size
        )
        output = Path(args.output)
        fingerprints.save(output)
        serialized = output.read_text(encoding="utf-8")
        texts = [text for _split, text in records]
        if leak_substrings_in_output(texts, serialized):
            output.unlink(missing_ok=True)
            raise ContractError("fingerprint output contained source text; refused")
        if '"text"' in serialized or "case_id" in serialized:
            output.unlink(missing_ok=True)
            raise ContractError("fingerprint output contained forbidden fields")
    except (ContractError, ValidationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0
