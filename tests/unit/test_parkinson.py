"""Audit 2026-12-13 (stage 2): Parkinson volatility over calendar days."""

from __future__ import annotations

import math

import pytest

from src.analysis.microstructure.volatility import realized_vol_parkinson

DAY = 86400.0


def test_parkinson_reference_value() -> None:
    sales = []
    ranges = [(10.0, 10.5), (10.2, 10.8), (9.9, 10.4)]
    for d, (lo, hi) in enumerate(ranges):
        sales += [{"price": lo, "timestamp": d * DAY + 10}, {"price": hi, "timestamp": d * DAY + 20}]
    mean_sq = sum(math.log(hi / lo) ** 2 for lo, hi in ranges) / 3
    expected = math.sqrt(mean_sq / (4 * math.log(2))) * math.sqrt(365)
    assert realized_vol_parkinson(sales) == pytest.approx(round(expected, 4))


def test_days_with_one_trade_are_ignored() -> None:
    sales = [{"price": 10.0 + d, "timestamp": d * DAY} for d in range(10)]
    assert realized_vol_parkinson(sales) is None


def test_no_timestamps_gives_none() -> None:
    assert realized_vol_parkinson([{"price": p} for p in (10.0, 10.5, 10.2, 10.8, 9.9, 10.4)]) is None
