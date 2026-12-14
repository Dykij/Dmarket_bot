"""
orderbook.py — DOM / Order Book analysis utilities (v14.0, v14.9.1 improved).

Provides:
  - find_gap_price():        Place listing into largest price gap
"""

from __future__ import annotations

from typing import Any

from src.utils.units import cents_to_usd


def _listing_price_usd(item: dict[str, Any]) -> float:
    """Listing price in USD: v2 `priceCents` (int), else v1 `price.USD` (cents, often a string).

    Audit 2026-12-13: the old code did int(round(price["USD"])) / 100.0 — TypeError on the
    string cents DMarket returns, and v2 listings (priceCents only) were silently dropped.
    Returns 0.0 for a missing or unparsable price.
    """
    raw = item.get("priceCents")
    if raw is None:
        price = item.get("price")
        raw = price.get("USD") if isinstance(price, dict) else None
    try:
        usd = cents_to_usd(raw) if raw is not None else 0.0
    except (TypeError, ValueError):
        return 0.0
    return usd if usd > 0 else 0.0


def find_gap_price(listings: list[dict[str, Any]], min_price: float) -> float:
    """
    Find the optimal listing price by placing into the largest price gap.

    Args:
        listings: DMarket listings with `priceCents` (v2) or {"price": {"USD": cents}} (v1)
        min_price: minimum acceptable sell price (buy_price + fees + margin)

    Returns:
        Optimal sell price in USD, or min_price * 1.03 if no suitable gap found.
    """
    if not listings or len(listings) < 2:
        return round(min_price * 1.03, 2)

    prices = sorted(p for p in (_listing_price_usd(item) for item in listings) if p > 0)

    if len(prices) < 2:
        return round(min_price * 1.03, 2)

    best_gap = 0.0
    best_upper = 0.0
    for i in range(len(prices) - 1):
        gap = prices[i + 1] - prices[i]
        # the listing goes 1 cent under the gap's upper edge, so that price must clear min_price
        if gap > best_gap and round(prices[i + 1] - 0.01, 2) >= min_price:
            best_gap = gap
            best_upper = prices[i + 1]

    if best_gap > 0:
        return round(best_upper - 0.01, 2)

    return round(min_price * 1.03, 2)
