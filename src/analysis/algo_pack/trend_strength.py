"""
trend_strength.py — Trend detection via LIS (Longest Increasing Subsequence).

Source: CP-Algorithms (LIS O(n log n))
Adapted for DMarket: measures trend strength from price history.

trend_strength = LIS / (LIS + LDS)  (audit 2026-12-13; was LIS / window_length)
  n/(n+1) = perfect uptrend
  ~0.5    = random walk or flat series
  1/(n+1) = perfect downtrend

Use: skip buys during sustained downtrend (trend_strength < threshold).
"""

from __future__ import annotations

import bisect
import logging

logger = logging.getLogger("TrendStrength")


def lis_length(prices: list[float]) -> int:
    """Length of longest strictly increasing subsequence.

    O(n log n) via patience sorting / binary search on tails.

    Source: CP-Algorithms longest_increasing_subsequence.html

    Args:
        prices: Sequence of numeric values.

    Returns:
        Length of the LIS.
    """
    if not prices:
        return 0

    tails: list[float] = []
    for price in prices:
        pos = bisect.bisect_left(tails, price)
        if pos == len(tails):
            tails.append(price)
        else:
            tails[pos] = price

    return len(tails)


def trend_strength(
    prices: list[float],
    window: int = 50,
) -> float:
    """Trend strength from LIS ratio.

    Args:
        prices: Historical prices (oldest first).
        window: Lookback window size.

    Returns:
        Float in [0.0, 1.0]. >0.5 = uptrend, <0.5 = downtrend.
    """
    if len(prices) < 3:
        return 0.5  # neutral — not enough data

    recent = prices[-window:]
    lis_len = lis_length(recent)
    # Audit 2026-12-13: LIS / n is ~2/sqrt(n) on a random walk (~0.27 at n=50), not 0.5.
    # LIS / (LIS + LDS) is symmetric: ~0.5 on a random walk or a flat series,
    # n/(n+1) on a strict uptrend, 1/(n+1) on a strict downtrend.
    lds_len = lis_length([-p for p in recent])

    return lis_len / (lis_len + lds_len)


# ══════════════════════════════════════════════════════════════════════
# Self-check
# ══════════════════════════════════════════════════════════════════════

def _demo() -> None:
    """Quick self-check for trend strength."""
    uptrend = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9]
    downtrend = [1.9, 1.8, 1.7, 1.6, 1.5, 1.4, 1.3, 1.2, 1.1, 1.0]
    random_walk = [1.0, 1.2, 0.9, 1.3, 0.8, 1.4, 0.7, 1.5, 0.6, 1.6]

    u = trend_strength(uptrend)
    d = trend_strength(downtrend)
    r = trend_strength(random_walk)

    print(f"[TrendStrength] Uptrend:   {u:.2f}")
    print(f"[TrendStrength] Downtrend: {d:.2f}")
    print(f"[TrendStrength] Random:    {r:.2f}")

    assert u > 0.8, f"Uptrend should be high: {u}"
    assert d < 0.3, f"Downtrend should be low: {d}"
    print("[TrendStrength] Self-check PASSED")


if __name__ == "__main__":
    _demo()
