"""Audit 2026-12-13 (stage 2): bias-corrected (Anis–Lloyd) Hurst exponent."""

from __future__ import annotations

import random

from src.analysis.algo_pack.regime_detector import hurst_exponent


def _series(seed: int, n: int = 200, phi: float = 0.0) -> list[float]:
    rng = random.Random(seed)
    prices = [100.0]
    e = 0.0
    for _ in range(n - 1):
        e = phi * e + rng.gauss(0, 0.01)  # AR(1) returns: phi>0 trending, phi<0 mean-reverting
        prices.append(prices[-1] * (1 + e))
    return prices


def _hs(phi: float) -> list[float]:
    out = [hurst_exponent(_series(s, phi=phi)) for s in range(200)]
    return [h for h in out if h is not None]


def test_random_walk_reads_about_one_half() -> None:
    hs = _hs(0.0)
    assert len(hs) == 200
    mean = sum(hs) / len(hs)
    assert 0.40 < mean < 0.55
    assert sum(h > 0.6 for h in hs) / len(hs) < 0.05  # was 0.81 before the correction


def test_trending_and_mean_reverting_are_separated() -> None:
    noise = sum(_hs(0.0)) / 200
    assert sum(_hs(0.5)) / 200 > noise + 0.1
    assert sum(_hs(-0.5)) / 200 < noise - 0.1


def test_non_finite_price_gives_none() -> None:
    prices = _series(1)
    prices[50] = float("nan")
    assert hurst_exponent(prices) is None
