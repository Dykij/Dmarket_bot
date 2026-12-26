"""
obi.py — Order Book Imbalance signals for DMarket (v14.3).

Functions:
  - Stoikov Micro-Price (OBI-adjusted fair price)
  - Simple OBI (best-level volume imbalance)
  - Queue Imbalance (bid/ask count ratio)
  - Avellaneda-Stoikov Reservation Price & Spread
"""

from __future__ import annotations

# ══════════════════════════════════════════════════════════════════════
# 1. STOIKOV MICRO-PRICE (OBI-adjusted fair price)
# ══════════════════════════════════════════════════════════════════════


def stoikov_micro_price(
    mid_price: float,
    spread: float,
    obi: float,
    calibration: float = 0.35,
) -> float:
    """
    OBI-adjusted fair price (Stoikov 2017).

    Formula:  P_micro = mid_price + c * spread * obi

    obi within [-1, 1] where +1 = max buyer pressure, -1 = max seller pressure.
    spread = best_ask - best_bid.  # P2-6: Fixed sign convention (was best_bid - best_ask)

    This micro-price is a better predictor of short-term mid-price
    movements than simple mid or VWAP (Stoikov 2017, Bieganowski 2026).
    """
    if spread <= 0:
        return mid_price
    return round(mid_price + calibration * spread * obi, 4)


def simple_obi(best_bid: float, best_ask: float,
               bid_count: int, ask_count: int) -> float:
    """
    Compute simple OBI in [-1, 1] range from best-level counts.

    obi = (bid_volume - ask_volume) / (bid_volume + ask_volume)
    """
    bid_vol = (best_bid or 0.01) * (bid_count or 0)
    ask_vol = (best_ask or 0.01) * (ask_count or 0)
    total = bid_vol + ask_vol
    if total == 0:
        return 0.0
    return round((bid_vol - ask_vol) / total, 4)


# ══════════════════════════════════════════════════════════════════════
# 3. QUEUE IMBALANCE (ratio for large-tick detection)
# ══════════════════════════════════════════════════════════════════════


def normalized_obi(bid_count: int, ask_count: int) -> float:
    """
    Normalized Order Book Imbalance in [-1, 1].

    Formula: OBI_norm = (bid_count - ask_count) / (bid_count + ask_count)
    The counts are all buy orders and all non-P2P offers of the title, not the queues at the best
    prices. Cont et al. (arXiv:1011.6402) is not the source of this formula.
    Independent of price level — works across all item categories.

    Returns:
        +1.0 = all buyers, no sellers (maximum bullish)
        -1.0 = all sellers, no buyers (maximum bearish)
         0.0 = balanced

    v17.3: Added as standard OBI metric for demand strategy.
    """
    total = bid_count + ask_count
    if total == 0:
        return 0.0
    return round((bid_count - ask_count) / total, 4)


def ofi(current_obi: float, previous_obi: float) -> float:
    """
    Change in OBI between two scans (called OFI in this code).

    OFI = OBI_current - OBI_previous
    Note (2026-12-14): this is the change of the count-based OBI proxy between two scans
    (ΔOBI), not Cont-Kukanov-Stoikov OFI (arXiv:1011.6402), which needs queue-size changes
    at the best bid/ask; DMarket aggregated-prices gives only total order/offer counts.

    The paper links its OFI to price changes within the same interval; its result on the
    strength of that link does not carry over to this value.

    Returns:
        > 0 = increasing buyer pressure (bullish momentum)
        < 0 = increasing seller pressure (bearish momentum)

    v17.3: Added for demand strategy signal persistence.
    """
    return round(current_obi - previous_obi, 4)


def obi_z_score(current_obi: float, historical_obis: list[float]) -> float | None:
    """
    Z-score of current OBI relative to historical distribution.

    z = (current - mean) / std

    Used for adaptive threshold calibration per-item.
    z > 1.5 = unusually high buyer pressure (strong signal)
    z < -1.5 = unusually high seller pressure (avoid)

    Returns None if insufficient history (<5 observations).
    """
    if len(historical_obis) < 5:
        return None
    import statistics
    mean = statistics.mean(historical_obis)
    std = statistics.stdev(historical_obis)
    if std < 0.001:  # Avoid division by zero
        return 0.0
    return round((current_obi - mean) / std, 2)


def queue_imbalance(
    bid_count: int,
    ask_count: int,
) -> float | None:
    """
    Ratio of all buy orders to all non-P2P offers of the title (bid_count / ask_count).

    Gould & Bonart: the imbalance of the best-price queues on an exchange predicts the
    direction of the next mid-price move. Not verified for these counts.
    q > 1.0 -> more buy orders than offers.
    q < 1.0 -> more offers than buy orders.

    Returns None if both counts are zero.
    v17.3: Returns large value (999.0) when ask_count=0 but bid_count>0
    (infinite demand, no supply) — consistent with normalized_obi behavior.
    """
    if bid_count <= 0 and ask_count <= 0:
        return None
    if ask_count <= 0:
        return 999.0  # Infinite demand, no supply
    return round(bid_count / ask_count, 4)


def queue_imbalance_signal(
    bid_count: int,
    ask_count: int,
) -> str:
    """
    Signal interpretation: "buy", "sell", "neutral".

    v17.3: Explicitly handles ask_count=0 (infinite demand) as "buy".
    Previously relied on queue_imbalance returning None, but that was
    changed to 999.0 for consistency with normalized_obi.
    """
    if bid_count <= 0 and ask_count <= 0:
        return "neutral"
    if ask_count <= 0:
        return "buy"  # No sellers = strong buy signal
    qi = bid_count / ask_count
    if qi > 1.5:
        return "buy"
    if qi < 0.5:
        return "sell"
    return "neutral"


# ══════════════════════════════════════════════════════════════════════
# 4. A-S RESERVATION PRICE (Avellaneda-Stoikov simplified)
# ══════════════════════════════════════════════════════════════════════


def reservation_price(
    mid_price: float,
    inventory_qty: int,
    target_qty: int,
    max_qty: int,
    volatility: float,
    gamma: float = 0.3,
    T_days: float = 7.0,
) -> float:
    """
    Mid price shifted against inventory. Used only for the sell price; the buy price is not
    shifted. With gamma 0.3, 7 days and volatility 0.40, full inventory (inventory_qty =
    max_qty, target_qty = 0) lowers it by about 0.09%.
    """
    if max_qty <= 0:
        return mid_price
    inventory_deviation = (inventory_qty - target_qty) / max_qty
    sigma_sq = max(volatility, 0.01) ** 2
    skew = gamma * sigma_sq * (T_days / 365.0)
    return mid_price - inventory_deviation * skew * mid_price
