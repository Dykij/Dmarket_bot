"""Audit 2026-12-13, stage 2 (S1-S5): fixes that do not change decisions on enabled paths.

S1 pipeline gate exceptions are logged at WARNING; S2 %B of 0.0 is kept; S3 Roll compares
half-spread with half-spread; S4 trend_strength is ~0.5 on a random walk; S5 Beta CDF is
monotone and matches the closed form.
"""

from __future__ import annotations

import logging
import math
import random

import pytest

from src.analysis.algo_pack.bayesian_stats import BetaDistribution
from src.analysis.algo_pack.trend_strength import trend_strength
from src.analysis.microstructure import volatility
from src.analysis.microstructure.volatility import roll_effective_spread, roll_signal
from src.core.target_sniping import microstructure_pipeline as mp

_FLAT_HISTORY = [10.0 + 0.1 * ((i % 3) - 1) for i in range(30)]


@pytest.fixture(autouse=True)
def _strict_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    # The pipeline returns at once when STRICT_MICROSTRUCTURE_FILTERS is off (config default False).
    monkeypatch.setattr(mp.Config, "STRICT_MICROSTRUCTURE_FILTERS", True)


def _run(price_history: list[float]) -> mp.MicrostructureResult:
    return mp.run_microstructure_pipeline(
        title="Test Item",
        base_price=10.0,
        best_ask=10.0,
        best_bid=9.9,
        ask_count=5,
        bid_count=5,
        price_history=price_history,
    )


def test_s2_pctb_zero_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(volatility, "bollinger_pctb", lambda *a, **k: 0.0)
    assert _run(_FLAT_HISTORY).bollinger_pctb == 0.0


def test_s2_pctb_none_becomes_half(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(volatility, "bollinger_pctb", lambda *a, **k: None)
    assert _run(_FLAT_HISTORY).bollinger_pctb == 0.5


def test_s1_gate_exception_logged_as_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(volatility, "bollinger_squeeze_signal", _boom)
    with caplog.at_level(logging.DEBUG):
        _run(_FLAT_HISTORY)
    hits = [r for r in caplog.records if "[Bollinger] Skipped: boom" in r.getMessage()]
    assert hits, "gate failure must be logged"
    assert all(r.levelno == logging.WARNING for r in hits)


def test_s3_roll_half_spread_is_neutral() -> None:
    prices = [10.0, 10.4] * 10  # bid-ask bounce: negative autocovariance
    roll = roll_effective_spread(prices)
    assert roll is not None and roll > 0
    avg = sum(prices) / len(prices)
    # best_ask exactly half a Roll spread above the average trade price: neither cheap nor expensive.
    # The old code compared it with the full spread (0.5 < 0.7) and said "cheap".
    assert roll_signal(prices, avg + roll / 2.0) is None
    assert roll_signal(prices, avg + roll) == "expensive"
    assert roll_signal(prices, avg) == "cheap"


def test_s4_trend_strength_random_walk_near_half() -> None:
    rng = random.Random(20261213)
    values = []
    for _ in range(400):
        p = 100.0
        series = []
        for _ in range(50):
            p += rng.gauss(0.0, 1.0)
            series.append(p)
        values.append(trend_strength(series))
    mean = sum(values) / len(values)
    assert 0.45 < mean < 0.55  # old LIS/n gave ~0.27


def test_s4_trend_strength_extremes() -> None:
    up = [float(i) for i in range(50)]
    assert trend_strength(up) == pytest.approx(50 / 51)
    assert trend_strength(up[::-1]) == pytest.approx(1 / 51)
    assert trend_strength([5.0] * 50) == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("a", "b"), [(2.0, 2.0), (2.0, 5.0), (0.5, 0.5), (8.0, 1.5), (3.0, 50.0), (90.0, 90.0)]
)
def test_s5_beta_cdf_monotone(a: float, b: float) -> None:
    # Old code (no symmetry switch): Beta(3,50) and Beta(90,90) fell back to 0 near x=1.
    dist = BetaDistribution(alpha=a, beta=b)
    grid = [i / 200 for i in range(1, 200)]
    cdf = [dist._beta_cdf(x) for x in grid]
    assert all(y2 >= y1 - 1e-12 for y1, y2 in zip(cdf, cdf[1:], strict=False))
    assert 0.0 <= cdf[0] and cdf[-1] <= 1.0
    assert cdf[-1] > 0.95


@pytest.mark.parametrize(
    ("a", "b"), [(2.5072768259076748, 0.2611170482677532), (0.3, 0.2), (3.0, 50.0), (90.0, 90.0)]
)
def test_s5_beta_cdf_threshold_no_recursion(a: float, b: float) -> None:
    # One ulp above (a+1)/(a+b+2) used to recurse (a,b)<->(b,a) until RecursionError.
    t = (a + 1.0) / (a + b + 2.0)
    dist = BetaDistribution(alpha=a, beta=b)
    for x in (math.nextafter(t, 0.0), t, math.nextafter(t, 1.0)):
        assert 0.0 <= dist._beta_cdf(x) <= 1.0
    assert dist._beta_cdf(math.nextafter(t, 1.0)) == pytest.approx(dist._beta_cdf(t), abs=1e-6)


@pytest.mark.parametrize("x", [0.1, 0.5, 0.7, 0.9, 0.99])
def test_s5_beta_cdf_closed_form(x: float) -> None:
    # Beta(2,2): F(x) = 3x^2 - 2x^3 ; Beta(1,3): F(x) = 1 - (1-x)^3
    assert BetaDistribution(alpha=2.0, beta=2.0)._beta_cdf(x) == pytest.approx(
        3 * x**2 - 2 * x**3, abs=1e-9
    )
    assert BetaDistribution(alpha=1.0, beta=3.0)._beta_cdf(x) == pytest.approx(
        1 - (1 - x) ** 3, abs=1e-9
    )
    assert not math.isnan(BetaDistribution(alpha=2.0, beta=2.0)._beta_cdf(x))
