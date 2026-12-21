---
status: accepted
date: 2026-12-21
deciders: Jordy Nicholas
---

# Holdout vault epochs and auditable rotation

## Context and Problem Statement

A sealed holdout is a finite statistical budget ([ADR 0007](0007-trusted-execution-boundary.md), [ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md)). Operators eventually need a **new** holdout. If rotation reuses cases, HMAC keys, or the query/adaptive budget, a "fresh" vault is a cosmetic reset: shingles can be correlated across epochs, and spent queries come back.

How do we rotate a holdout vault so the new epoch has a fresh key and a fresh evaluation budget, retired epochs stay readable for audit, and overlap cannot silently restore spent budget?

## Decision Drivers

* Zero-leak: rotation errors, logs, and the audit ledger must never contain plaintext holdout items, prompts, or expected outputs ([ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md)).
* Fail-closed default: exact `case_digest` overlap with the immediately preceding epoch aborts with no mutation.
* Monotonic `epoch_id` starting at 1. `randi vault epochs` synthesizes an in-memory `epoch_id = 1` view for un-epoch'd vaults without writing; `rotate()` performs the migration writes.
* Fresh per-epoch HMAC key (`hmac_key_id`) so keyed shingles cannot be correlated across epochs ([ADR 0006](0006-change-inspector-and-security-controls.md), [ADR 0011](0011-hmac-shingle-fpr-calibration.md)).
* Isolated evaluation budget in SQLite (`sqlite_budget.py` and the vault query counter). Retired epochs remain readable; they must not accept new consumes.
* Runtime stays stdlib + `pydantic>=2.0`. Paths go through `domain/paths.py`.
* Audited override only: `--allow-overlap` requires a non-empty `--reason`, persisted on `VaultEpochRecord.override_reason`.

## Considered Options

* Directory vault with monotonic epochs, per-epoch HMAC key, digest-only append-only ledger, fail-closed overlap, and isolated SQLite budgets
* In-place overwrite of `cases.jsonl` with a note in git
* Soft rotate that keeps the HMAC key and query counter

## Decision Outcome

Chosen option: **"Directory vault with monotonic epochs, fresh HMAC keys, digest-only ledger, fail-closed overlap"**.

### Commands

```text
randi vault rotate --vault <dir> --new-holdout <file> [--allow-overlap --reason <text>]
randi vault epochs --vault <dir> [--format json|md]
```

`--vault` is a directory (created on first rotate if needed). `--new-holdout` is a sealed-cases JSONL file. Both paths are validated with `domain/paths.py`.

### Epoch record (aggregates only)

`VaultEpochRecord` (`schema_version=1`, frozen, extra forbid):

* `epoch_id: int` (`ge=1`)
* `created_at_utc: str` (UTC, `Z` suffix)
* `retired_at_utc: str | None` (derived on listing when a later epoch exists)
* `holdout_digest: str` (SHA-256 over the sorted per-case `case_digest`s — never the payloads)
* `hmac_key_id: str` (identifier of the epoch's HMAC key; **not** the key bytes)
* `n_cases: int` (`ge=0`)
* `overlap_count: int` (`ge=0`) — exact `case_digest` matches against the immediately preceding active epoch (`0` for epoch 1)
* `override_reason: str | None`

The rotation ledger is append-only JSONL of these records. It never stores plaintext holdout items, raw HMAC keys, or `case_id`s.

### Rotation rules

1. Load the current active epoch (missing ledger + existing `cases.jsonl` migrates as epoch 1). If the directory is empty, `--new-holdout` becomes epoch 1 with `overlap_count=0`.
2. Compute exact `case_digest` overlap against the immediately preceding active epoch.
3. **Default (fail-closed):** if `overlap_count > 0` and `--allow-overlap` is not set, abort with a content-free error that reports `overlap_count` only. The vault directory is not mutated.
4. **Override:** `--allow-overlap` requires a non-empty `--reason` (reject empty or whitespace). The stripped reason is stored as `override_reason`.
5. Mint `epoch_id = prev + 1` and a **new** HMAC key (`hmac_key_id`). Previous keys remain on disk for audit of old fingerprints; they are never written to the ledger or to stdout.
6. Copy the previous epoch's cases to a retired, read-only location. `consume_query` and budget `transact` on a retired epoch fail closed.
7. Install the new holdout as the active `cases.jsonl`. Start a **fresh** query counter and, when a vault `budget.sqlite` exists, a fresh adaptive-budget row isolated to the new `epoch_id`. Prior epoch consumption stays readable.
8. Append one `VaultEpochRecord` to `epochs.jsonl`.

`randi vault epochs` lists every epoch (active and retired) with the record fields plus per-epoch budget consumption (`query_count`, adaptive `budget_consumed` when a budget DB is present), in JSON or Markdown.

### Consequences

* Good, because a new epoch cannot be correlated to the old one via HMAC shingles, and cannot reuse the spent query/adaptive budget.
* Good, because overlap is an explicit, auditable exception rather than a silent refresh of the same cases.
* Good, because existing file-based vaults (`randi run --vault cases.jsonl`) keep working; a directory without a ledger lists as epoch 1 without mutation and migrates on `rotate()`.
* Bad, because operators must generate a genuinely new holdout (or pass `--allow-overlap --reason`) instead of reshuffling the same JSONL.
* Bad, because retired HMAC keys still exist on disk; filesystem ACLs remain an operational concern. The ledger and CLI output still omit key material.

## Validation

* Rotate creates `epoch_id = prev+1`, a new `hmac_key_id`, `query_count=0` on the new epoch, and leaves the previous epoch's counter unchanged and read-only.
* Default overlap (`overlap_count > 0`) exits `2`, reports the count, writes nothing, and leaks no holdout text.
* `--allow-overlap` without a non-empty `--reason` is rejected. With a reason, the ledger stores `override_reason` and the overlap count — still no plaintext cases.
* `vault epochs` JSON/Markdown contain digests and ids, never holdout phrases or raw keys. On a legacy (un-epoch'd) vault the listing is strictly read-only: files and mtimes are unchanged.
* Un-epoch'd query-state / budget SQLite files migrate as `epoch_id = 1` during `rotate()`.
* HMAC key files are created with `O_EXCL` at mode `0o600` (no umask window). `cases.jsonl` is replaced atomically (temp + fsync + `os.replace`); a later `rotate()` failure rolls the vault back.
* BDD: `tests/features/vault_rotate_epochs.feature`.

## Pros and Cons of the Options

### Epoch directory + digest ledger + fresh keys and budgets

* Good, because it matches the statistical meaning of a new holdout: new sample, new key, new budget.
* Bad, because operators must keep the vault directory together (cases, keys, sqlite, ledger).

### In-place overwrite

* Bad, because git history of `cases.jsonl` is not an audit log of overlap, keys, or budget, and it often contains plaintext.

### Soft rotate (same key, same counter)

* Bad, because it is the cosmetic budget reset this ADR exists to prevent.

## More Information

`case_digest` is `SealedCase.digest()` (canonical SHA-256 of the sealed payload). Overlap is set intersection of those digests, not fuzzy shingle matching. Shingle correlation is prevented by the new HMAC key, not by the overlap check.

Related: [ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md), [ADR 0006](0006-change-inspector-and-security-controls.md), [ADR 0007](0007-trusted-execution-boundary.md), [ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md), [ADR 0011](0011-hmac-shingle-fpr-calibration.md).
