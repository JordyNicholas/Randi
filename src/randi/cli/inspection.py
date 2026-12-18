"""Optional ChangeInspector wiring shared by `compare` and `run`."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

from randi.adapters.inspector import DiffInspector, load_changed_paths
from randi.domain.errors import ContractError
from randi.domain.fingerprints import (
    DEFAULT_HMAC_KEY_ENV,
    VaultFingerprints,
    load_hmac_key_from_env,
)
from randi.domain.models import Policy, TamperFinding
from randi.domain.paths import read_text_limited


def add_inspection_arguments(parser: ArgumentParser) -> None:
    parser.add_argument(
        "--diff",
        help="Unified diff file to inspect for protected paths and shingle leaks",
    )
    parser.add_argument(
        "--changed-files",
        help="Newline-delimited repo-relative paths (optional addition to --diff)",
    )
    parser.add_argument(
        "--fingerprints",
        help="VaultFingerprints JSON path (HMAC shingles, no raw text)",
    )
    parser.add_argument(
        "--hmac-key-env",
        default=DEFAULT_HMAC_KEY_ENV,
        help=(
            "Environment variable holding the HMAC key "
            f"(default: {DEFAULT_HMAC_KEY_ENV}). Never pass the secret itself."
        ),
    )


def inspect_from_args(args: Namespace, policy: Policy) -> tuple[TamperFinding, ...]:
    has_diff = bool(args.diff)
    has_paths = bool(args.changed_files)
    has_fps = bool(args.fingerprints)
    if has_fps and not (has_diff or has_paths):
        raise ContractError("--fingerprints requires --diff and/or --changed-files")
    if not has_diff and not has_paths:
        return ()
    diff_text = read_text_limited(Path(args.diff), what="diff") if has_diff else None
    changed_paths = load_changed_paths(Path(args.changed_files)) if has_paths else ()
    fingerprints = None
    hmac_key = None
    if has_fps:
        fingerprints = VaultFingerprints.load(Path(args.fingerprints))
        hmac_key = load_hmac_key_from_env(args.hmac_key_env)
    inspector = DiffInspector(
        policy=policy,
        diff_text=diff_text,
        changed_paths=changed_paths,
        fingerprints=fingerprints,
        hmac_key=hmac_key,
    )
    return inspector.inspect()
