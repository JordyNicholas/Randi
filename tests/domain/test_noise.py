"""Seeded vs CSPRNG noise sources used by Thresholdout."""

from __future__ import annotations

import math
import statistics

import pytest

from randi.domain.errors import ContractError
from randi.domain.noise import CsprngNoise, NoiseFamily, SeededNoise


def test_seeded_laplace_scale_zero_is_zero() -> None:
    noise = SeededNoise(seed=42)
    assert noise.sample(family=NoiseFamily.LAPLACE, scale=0.0) == 0.0
    assert noise.sample(family=NoiseFamily.GAUSSIAN, scale=0.0) == 0.0


def test_seeded_laplace_is_deterministic() -> None:
    a = SeededNoise(seed=7)
    b = SeededNoise(seed=7)
    draws_a = [a.sample(family=NoiseFamily.LAPLACE, scale=0.5) for _ in range(20)]
    draws_b = [b.sample(family=NoiseFamily.LAPLACE, scale=0.5) for _ in range(20)]
    assert draws_a == draws_b
    assert any(x != 0.0 for x in draws_a)


def test_seeded_gaussian_is_deterministic() -> None:
    a = SeededNoise(seed=11)
    b = SeededNoise(seed=11)
    assert [a.sample(family=NoiseFamily.GAUSSIAN, scale=1.0) for _ in range(8)] == [
        b.sample(family=NoiseFamily.GAUSSIAN, scale=1.0) for _ in range(8)
    ]


def test_different_seeds_diverge() -> None:
    a = SeededNoise(seed=1).sample(family=NoiseFamily.LAPLACE, scale=1.0)
    b = SeededNoise(seed=2).sample(family=NoiseFamily.LAPLACE, scale=1.0)
    assert a != b


def test_csprng_laplace_is_finite_and_centered() -> None:
    noise = CsprngNoise()
    draws = [noise.sample(family=NoiseFamily.LAPLACE, scale=1.0) for _ in range(400)]
    assert all(math.isfinite(x) for x in draws)
    assert abs(statistics.mean(draws)) < 0.5


def test_csprng_open_unit_interval_formula_avoids_zero() -> None:
    # (randbits(53) + 0.5) / 2**53 is never 0.0; log remains finite even if
    # the 2**53-1 endpoint rounds to 1.0 in float64.
    low = (0 + 0.5) / (1 << 53)
    high = ((1 << 53) - 1 + 0.5) / (1 << 53)
    assert low > 0.0
    assert math.isfinite(math.log(low))
    assert math.isfinite(math.log(high))
    draws = [
        CsprngNoise().sample(family=NoiseFamily.LAPLACE, scale=1.0) for _ in range(200)
    ]
    assert all(math.isfinite(x) for x in draws)


def test_noise_rejects_non_finite_or_negative_scale() -> None:
    noise = SeededNoise(seed=1)
    with pytest.raises(ContractError):
        noise.sample(family=NoiseFamily.LAPLACE, scale=-0.1)
    with pytest.raises(ContractError):
        noise.sample(family=NoiseFamily.GAUSSIAN, scale=math.nan)
