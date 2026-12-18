"""Scrubbed subprocess environment (ADR 0006, ADR 0007)."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence

from randi.domain.errors import ContractError

DEFAULT_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "LC_MESSAGES",
    "TZ",
)

_SECRET_MARKERS = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "HMAC",
    "CREDENTIAL",
    "VAULT",
    "PRIVATE",
)


def looks_like_secret_name(name: str) -> bool:
    upper = name.upper()
    if upper.startswith("RANDI_") or upper.startswith("GATE_"):
        return True
    return any(marker in upper for marker in _SECRET_MARKERS)


def reject_secret_env_name(name: str) -> None:
    if not name or name != name.strip() or "=" in name or "\x00" in name:
        raise ContractError("invalid environment variable name")
    if looks_like_secret_name(name):
        raise ContractError(
            "refusing to pass an environment variable that looks like a secret"
        )


def build_scrubbed_env(
    *,
    extra_allowlist: Sequence[str] = (),
    extra_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build a child env from an explicit allowlist. Never inherits os.environ."""
    names = set(DEFAULT_ENV_ALLOWLIST)
    names.update(extra_allowlist)
    extra = dict(extra_env or {})
    for name in (*names, *extra):
        reject_secret_env_name(name)
    env: dict[str, str] = {}
    for name in names:
        value = os.environ.get(name)
        if value is not None:
            env[name] = value
    for name, value in extra.items():
        if "\x00" in value:
            raise ContractError("environment variable value contains a null byte")
        env[name] = value
    return env
