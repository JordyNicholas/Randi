"""Laplace / Gaussian noise for Thresholdout. Stdlib only (ADR 0004, ADR 0009).

Two sources are supported:

* ``SeededNoise`` — ``random.Random(seed)`` for deterministic tests. This is
  **not** cryptographic and is **not** the paper's private randomness.
* ``CsprngNoise`` — ``secrets`` / ``os.urandom`` for operator-facing MCP
  deployments. Documented as the production default via ``--rng csprng``.
"""

from __future__ import annotations

import math
import os
import random
import secrets
from enum import StrEnum
from typing import Protocol

from randi.domain.errors import ContractError


class NoiseFamily(StrEnum):
    LAPLACE = "laplace"
    GAUSSIAN = "gaussian"


class NoiseSource(Protocol):
    def sample(self, *, family: NoiseFamily, scale: float) -> float: ...


def _require_scale(scale: float) -> float:
    if not math.isfinite(scale) or scale < 0:
        raise ContractError("noise scale must be a finite number >= 0")
    return scale


def _laplace(unit_open: float, unit_open_2: float, scale: float) -> float:
    """Difference of two Exp(1/scale) draws. ``unit_open`` is in (0, 1)."""
    if scale == 0.0:
        return 0.0
    return -scale * math.log(unit_open) - (-scale * math.log(unit_open_2))


def _gaussian(u1: float, u2: float, scale: float) -> float:
    """Box-Muller. ``u1``/``u2`` in (0, 1)."""
    if scale == 0.0:
        return 0.0
    radius = math.sqrt(-2.0 * math.log(u1))
    return scale * radius * math.cos(2.0 * math.pi * u2)


class SeededNoise:
    """Deterministic noise. Tests and ``--rng seeded`` only; not CSPRNG."""

    def __init__(self, seed: int = 42) -> None:
        self._rng = random.Random(seed)

    def sample(self, *, family: NoiseFamily, scale: float) -> float:
        scale = _require_scale(scale)
        if scale == 0.0:
            return 0.0
        if family is NoiseFamily.LAPLACE:
            return self._rng.expovariate(1.0 / scale) - self._rng.expovariate(
                1.0 / scale
            )
        u1 = max(self._rng.random(), 2.0**-53)
        u2 = max(self._rng.random(), 2.0**-53)
        return _gaussian(u1, u2, scale)


def _csprng_unit_open() -> float:
    """Uniform in (0, 1), never 0 or 1, so logs are finite."""
    n = int.from_bytes(secrets.token_bytes(8), "big")
    return (n + 1) / (2**64 + 1)


class CsprngNoise:
    """Cryptographic noise via ``secrets`` (and ``os.urandom`` under it)."""

    def sample(self, *, family: NoiseFamily, scale: float) -> float:
        scale = _require_scale(scale)
        if scale == 0.0:
            return 0.0
        # Touch os.urandom so the CSPRNG path is explicit and auditable.
        os.urandom(1)
        if family is NoiseFamily.LAPLACE:
            return _laplace(_csprng_unit_open(), _csprng_unit_open(), scale)
        return _gaussian(_csprng_unit_open(), _csprng_unit_open(), scale)
