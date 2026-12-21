"""Auditable holdout vault rotation (ADR 0013). Digest-only; no plaintext cases."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from randi.adapters.holdout_vault import JsonlHoldoutVault, load_sealed_jsonl
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.domain.adaptive import MechanismKind
from randi.domain.digests import sha256_hex
from randi.domain.errors import ContractError
from randi.domain.models import VaultEpochRecord
from randi.domain.paths import read_text_limited, validate_fs_path
from randi.domain.sealed import SealedCase

LEDGER_NAME = "epochs.jsonl"
CASES_NAME = "cases.jsonl"
QUERY_STATE_NAME = "query.sqlite"
BUDGET_NAME = "budget.sqlite"
KEYS_DIR = "keys"
RETIRED_DIR = "retired"
HMAC_KEY_BYTES = 32


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def holdout_digest(cases: tuple[SealedCase, ...]) -> str:
    joined = "\n".join(sorted(case.digest() for case in cases))
    return sha256_hex(joined.encode("utf-8"))


def case_digest_set(cases: tuple[SealedCase, ...]) -> set[str]:
    return {case.digest() for case in cases}


def overlap_count(
    previous: tuple[SealedCase, ...], incoming: tuple[SealedCase, ...]
) -> int:
    return len(case_digest_set(previous) & case_digest_set(incoming))


class VaultDirectory:
    """Directory-backed vault with monotonic epochs and a digest-only ledger."""

    def __init__(self, root: Path) -> None:
        self.root = validate_fs_path(root)

    @property
    def cases_path(self) -> Path:
        return self.root / CASES_NAME

    @property
    def ledger_path(self) -> Path:
        return self.root / LEDGER_NAME

    @property
    def query_state_path(self) -> Path:
        return self.root / QUERY_STATE_NAME

    @property
    def budget_path(self) -> Path:
        return self.root / BUDGET_NAME

    def query_vault(self, *, read_only: bool = False) -> JsonlHoldoutVault:
        return JsonlHoldoutVault(
            self.cases_path,
            self.query_state_path,
            read_only=read_only,
        )

    def rotate(
        self,
        new_holdout: Path,
        *,
        allow_overlap: bool = False,
        reason: str | None = None,
    ) -> VaultEpochRecord:
        validate_fs_path(new_holdout)
        incoming = load_sealed_jsonl(new_holdout)
        records = self._read_ledger()
        current_cases = self._current_cases()
        if allow_overlap:
            cleaned_reason = _require_reason(reason)
        else:
            if reason is not None and reason.strip() != "":
                raise ContractError("reason requires --allow-overlap")
            cleaned_reason = None
        overlap = (
            overlap_count(current_cases, incoming) if current_cases is not None else 0
        )
        if overlap > 0 and not allow_overlap:
            raise ContractError(f"holdout overlap_count={overlap}; rotation refused")
        self.root.mkdir(parents=True, exist_ok=True)
        snapshot = _capture_tree(self.root)
        try:
            if current_cases is None and not records:
                return self._install_epoch(
                    incoming,
                    epoch_id=1,
                    overlap=0,
                    override_reason=cleaned_reason,
                    retire=None,
                )
            if not records:
                records = [self._migrate_epoch_one(current_cases or incoming)]
            previous = records[-1]
            if current_cases is not None:
                self._retire_cases(previous.epoch_id, current_cases)
            record = self._install_epoch(
                incoming,
                epoch_id=previous.epoch_id + 1,
                overlap=overlap,
                override_reason=cleaned_reason,
                retire=previous,
            )
            self.query_vault().start_next_epoch()
            if self.budget_path.is_file():
                SqliteBudgetLedger(
                    self.budget_path,
                    max_budget=_budget_max(self.budget_path),
                    mechanism=_budget_mechanism(self.budget_path),
                ).archive_and_reset()
            return record
        except Exception:
            with contextlib.suppress(OSError):
                _restore_tree(self.root, snapshot)
            raise

    def list_epochs(self) -> tuple[dict[str, object], ...]:
        if not self.root.exists():
            raise ContractError("vault directory is missing")
        records = list(self._read_ledger())
        if not records and self.cases_path.is_file():
            records = [self._legacy_epoch_view()]
        query_counts: dict[int, int] = {}
        if self.query_state_path.is_file():
            query_counts = self.query_vault().query_counts_by_epoch()
        budget_counts: dict[int, int] = {}
        if self.budget_path.is_file():
            ledger = SqliteBudgetLedger(
                self.budget_path,
                max_budget=_budget_max(self.budget_path),
                mechanism=_budget_mechanism(self.budget_path),
            )
            budget_counts = ledger.consumption_by_epoch()
        listed: list[dict[str, object]] = []
        active_id = records[-1].epoch_id if records else 0
        for index, record in enumerate(records):
            retired_at = record.retired_at_utc
            if retired_at is None and index + 1 < len(records):
                retired_at = records[index + 1].created_at_utc
            payload = record.model_dump(mode="json")
            payload["retired_at_utc"] = retired_at
            payload["query_count"] = query_counts.get(record.epoch_id, 0)
            payload["budget_consumed"] = budget_counts.get(record.epoch_id, 0)
            payload["active"] = record.epoch_id == active_id
            listed.append(payload)
        return tuple(listed)

    def render_json(self) -> str:
        return (
            json.dumps({"epochs": list(self.list_epochs())}, indent=2, sort_keys=True)
            + "\n"
        )

    def render_markdown(self) -> str:
        rows = self.list_epochs()
        lines = ["# Vault epochs", ""]
        if not rows:
            lines.append("No epochs.")
            lines.append("")
            return "\n".join(lines)
        for row in rows:
            epoch_id = row["epoch_id"]
            active = "active" if row["active"] else "retired"
            lines.extend(
                [
                    f"## Epoch {epoch_id} ({active})",
                    f"- created_at_utc: {row['created_at_utc']}",
                    f"- retired_at_utc: {row['retired_at_utc']}",
                    f"- holdout_digest: {row['holdout_digest']}",
                    f"- hmac_key_id: {row['hmac_key_id']}",
                    f"- n_cases: {row['n_cases']}",
                    f"- overlap_count: {row['overlap_count']}",
                    f"- override_reason: {row['override_reason']}",
                    f"- query_count: {row['query_count']}",
                    f"- budget_consumed: {row['budget_consumed']}",
                    "",
                ]
            )
        return "\n".join(lines)

    def _current_cases(self) -> tuple[SealedCase, ...] | None:
        if not self.cases_path.is_file():
            return None
        return load_sealed_jsonl(self.cases_path)

    def _read_ledger(self) -> tuple[VaultEpochRecord, ...]:
        if not self.ledger_path.is_file():
            return ()
        text = read_text_limited(self.ledger_path, what="epoch ledger")
        records: list[VaultEpochRecord] = []
        for line_no, raw in enumerate(text.splitlines(), start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                payload: object = json.loads(line)
                if not isinstance(payload, dict):
                    raise ContractError("epoch ledger is invalid")
                records.append(
                    VaultEpochRecord.model_validate(cast(dict[str, object], payload))
                )
            except (
                json.JSONDecodeError,
                RecursionError,
                ValidationError,
                ValueError,
            ) as exc:
                raise ContractError(f"epoch ledger row {line_no} is invalid") from exc
        return tuple(records)

    def _legacy_epoch_view(self) -> VaultEpochRecord:
        """In-memory epoch 1 for an un-epoch'd vault. Does not write."""
        cases = load_sealed_jsonl(self.cases_path)
        created = datetime.fromtimestamp(self.cases_path.stat().st_mtime, UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        return VaultEpochRecord(
            epoch_id=1,
            created_at_utc=created,
            holdout_digest=holdout_digest(cases),
            hmac_key_id="unmigrated",
            n_cases=len(cases),
            overlap_count=0,
        )

    def _migrate_epoch_one(self, cases: tuple[SealedCase, ...]) -> VaultEpochRecord:
        record = VaultEpochRecord(
            epoch_id=1,
            created_at_utc=utc_now_iso(),
            holdout_digest=holdout_digest(cases),
            hmac_key_id=self._mint_hmac_key(),
            n_cases=len(cases),
            overlap_count=0,
        )
        self._append_ledger(record)
        self.query_vault()
        return record

    def _install_epoch(
        self,
        cases: tuple[SealedCase, ...],
        *,
        epoch_id: int,
        overlap: int,
        override_reason: str | None,
        retire: VaultEpochRecord | None,
    ) -> VaultEpochRecord:
        del retire
        key_id = self._mint_hmac_key()
        _write_cases(self.cases_path, cases)
        record = VaultEpochRecord(
            epoch_id=epoch_id,
            created_at_utc=utc_now_iso(),
            holdout_digest=holdout_digest(cases),
            hmac_key_id=key_id,
            n_cases=len(cases),
            overlap_count=overlap,
            override_reason=override_reason,
        )
        self._append_ledger(record)
        self.query_vault()
        return record

    def _retire_cases(self, epoch_id: int, cases: tuple[SealedCase, ...]) -> None:
        dest = self.root / RETIRED_DIR / str(epoch_id) / CASES_NAME
        dest.parent.mkdir(parents=True, exist_ok=True)
        _write_cases(dest, cases)
        dest.chmod(0o444)

    def _append_ledger(self, record: VaultEpochRecord) -> None:
        payload = record.model_dump(mode="json")
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with self.ledger_path.open("a", encoding="utf-8") as handle:
            handle.write(serialized + "\n")

    def _mint_hmac_key(self) -> str:
        key_id = "k-" + secrets.token_hex(8)
        directory = self.root / KEYS_DIR
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / key_id
        payload = secrets.token_bytes(HMAC_KEY_BYTES)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            try:
                os.fchmod(fd, 0o600)
                _write_all(fd, payload)
                os.fsync(fd)
            except BaseException:
                with contextlib.suppress(OSError):
                    path.unlink()
                raise
        finally:
            os.close(fd)
        return key_id


def _write_cases(path: Path, cases: tuple[SealedCase, ...]) -> None:
    validate_fs_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = ("\n".join(case.model_dump_json() for case in cases) + "\n").encode("utf-8")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        try:
            _write_all(fd, body)
            os.fsync(fd)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise
    finally:
        os.close(fd)
    try:
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    offset = 0
    while offset < len(data):
        offset += os.write(fd, view[offset:])


def _capture_tree(root: Path) -> dict[str, tuple[bytes, int]]:
    captured: dict[str, tuple[bytes, int]] = {}
    if not root.exists():
        return captured
    for path in root.rglob("*"):
        if path.is_file():
            rel = str(path.relative_to(root))
            captured[rel] = (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
    return captured


def _restore_tree(root: Path, captured: dict[str, tuple[bytes, int]]) -> None:
    if not root.exists():
        return
    for path in list(root.rglob("*")):
        if path.is_file() and str(path.relative_to(root)) not in captured:
            with contextlib.suppress(OSError):
                path.unlink()
    for rel, (data, mode) in captured.items():
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest.chmod(0o600)
        dest.write_bytes(data)
        dest.chmod(mode)
    directories = sorted(
        (path for path in root.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for directory in directories:
        with contextlib.suppress(OSError):
            directory.rmdir()


def _require_reason(reason: str | None) -> str:
    if reason is None or reason.strip() == "":
        raise ContractError("allow-overlap requires a non-empty reason")
    return reason.strip()


def _budget_max(path: Path) -> int:
    from randi.adapters.sqlite_util import open_sqlite

    with open_sqlite(path, what="budget") as conn:
        row = conn.execute(
            "SELECT max_budget FROM budget_state WHERE id = 1"
        ).fetchone()
    if row is None:
        raise ContractError("budget state is missing")
    return int(row[0])


def _budget_mechanism(path: Path) -> MechanismKind:
    from randi.adapters.sqlite_util import open_sqlite

    with open_sqlite(path, what="budget") as conn:
        row = conn.execute("SELECT mechanism FROM budget_state WHERE id = 1").fetchone()
    if row is None:
        raise ContractError("budget state is missing")
    return MechanismKind(str(row[0]))
