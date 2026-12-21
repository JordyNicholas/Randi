"""`randi vault rotate` and `randi vault epochs` (ADR 0013)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from randi.adapters.vault_epochs import VaultDirectory
from randi.domain.errors import ContractError
from randi.domain.paths import validate_fs_path

VAULT_HELP = "Rotate a holdout vault epoch or list epoch audit records"
VAULT_DESCRIPTION = (
    "Manage sealed holdout vault epochs. `rotate` installs a new holdout with a "
    "fresh HMAC key and isolated evaluation budget. Exact case_digest overlap "
    "with the previous epoch is refused unless --allow-overlap --reason is set. "
    "The epoch ledger stores digests only; plaintext holdout is never written."
)
ROTATE_HELP = "Install a new holdout epoch (fail-closed on overlap)"
EPOCHS_HELP = "List active and retired vault epochs (digest-only)"


def configure_vault_parser(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="vault_command")
    rotate = sub.add_parser(
        "rotate",
        help=ROTATE_HELP,
        description=(
            "Replace the active holdout with --new-holdout. Overlap against the "
            "immediately preceding epoch aborts without mutating the vault unless "
            "--allow-overlap is set with a non-empty --reason."
        ),
    )
    rotate.add_argument("--vault", required=True, help="Vault directory")
    rotate.add_argument(
        "--new-holdout",
        required=True,
        help="Sealed-cases JSONL for the new epoch",
    )
    rotate.add_argument(
        "--allow-overlap",
        action="store_true",
        help="Permit exact case_digest overlap with the previous epoch",
    )
    rotate.add_argument(
        "--reason",
        help="Required non-empty override reason when --allow-overlap is set",
    )
    epochs = sub.add_parser(
        "epochs",
        help=EPOCHS_HELP,
        description="List every epoch with digest-only fields and budget consumption.",
    )
    epochs.add_argument("--vault", required=True, help="Vault directory")
    epochs.add_argument(
        "--format",
        choices=("json", "md"),
        default="md",
        help="Output format (default: md)",
    )


def run_vault(args: argparse.Namespace) -> int:
    command = getattr(args, "vault_command", None)
    if command == "rotate":
        return _run_rotate(args)
    if command == "epochs":
        return _run_epochs(args)
    print(
        "error: expected `randi vault rotate` or `randi vault epochs`",
        file=sys.stderr,
    )
    return 2


def _run_rotate(args: argparse.Namespace) -> int:
    try:
        vault = VaultDirectory(validate_fs_path(Path(args.vault)))
        record = vault.rotate(
            Path(args.new_holdout),
            allow_overlap=bool(args.allow_overlap),
            reason=args.reason,
        )
    except (ContractError, ValidationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"rotated to epoch_id={record.epoch_id} "
        f"overlap_count={record.overlap_count} "
        f"hmac_key_id={record.hmac_key_id} "
        f"n_cases={record.n_cases}"
    )
    return 0


def _run_epochs(args: argparse.Namespace) -> int:
    try:
        vault = VaultDirectory(validate_fs_path(Path(args.vault)))
        if args.format == "json":
            rendered = vault.render_json()
        else:
            rendered = vault.render_markdown()
    except (ContractError, ValidationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(rendered, end="" if rendered.endswith("\n") else "\n")
    return 0
