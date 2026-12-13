"""Audit 2026-12-13 (stage 2): Kyle λ = OLS slope of returns on signed flow (scale-free);
Amihud = mean daily |return| / daily dollar volume."""

from __future__ import annotations

import pytest

from src.analysis.microstructure.volatility import adverse_selection_check, amihud_illiquidity, kyle_lambda

DAY = 86400.0


def _trades(prices: list[float], sides: list[int]) -> list[dict]:
    return [{"price": p, "side": s} for p, s in zip(prices, sides, strict=True)]


def test_kyle_reference_value() -> None:
    prices = [10.0, 10.1, 10.0, 10.2, 10.1]
    sides = [1, 1, -1, 1, -1]
    r = [(b - a) / a for a, b in zip(prices, prices[1:])]
    q = sides[1:]
    expected = sum(x * y for x, y in zip(r, q)) / sum(y * y for y in q)
    assert kyle_lambda(_trades(prices, sides)) == pytest.approx(expected, abs=1e-6)


def test_kyle_is_scale_free() -> None:
    sides = [1, 1, -1, 1, -1]
    cheap = kyle_lambda(_trades([1.0, 1.01, 1.0, 1.02, 1.01], sides))
    dear = kyle_lambda(_trades([500.0, 505.0, 500.0, 510.0, 505.0], sides))
    assert cheap == pytest.approx(dear, abs=1e-6)


def test_noise_on_an_expensive_item_no_longer_fails_the_gate() -> None:
    # alternating ±1% around $500 with alternating sides that oppose the move: no impact
    prices = [500.0, 505.0, 500.0, 505.0, 500.0, 505.0]
    sides = [1, -1, 1, -1, 1, -1]
    ok, reason = adverse_selection_check(_trades(prices, sides), max_kyle=0.05, max_amihud=0.10)
    assert ok, reason


def test_kyle_needs_three_signed_returns() -> None:
    assert kyle_lambda(_trades([10.0, 10.1, 10.2], [1, 1, 1])) is None


def test_amihud_reference_value() -> None:
    sales = [
        {"price": 10.0, "timestamp": 0 * DAY + 100},
        {"price": 11.0, "timestamp": 1 * DAY + 100},
        {"price": 11.0, "timestamp": 1 * DAY + 200},
        {"price": 9.9, "timestamp": 2 * DAY + 100},
    ]
    # day1: |11/10-1| / 22 = 0.1/22 ; day2: |9.9/11-1| / 9.9 = 0.1/9.9
    expected = (0.1 / 22 + 0.1 / 9.9) / 2
    assert amihud_illiquidity(sales) == pytest.approx(expected, rel=1e-6)


def test_amihud_needs_timestamps() -> None:
    assert amihud_illiquidity([{"price": 10.0}, {"price": 11.0}, {"price": 12.0}, {"price": 13.0}]) is None
