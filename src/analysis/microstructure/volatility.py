"""
volatility.py — Volatility, spread, and seasonality instruments for DMarket (v14.3).

Functions:
  - Time-of-Day / Day-of-Week Seasonality Multipliers
  - Adverse Selection: Kyle lambda, Amihud illiquidity, combined check
  - Realized Volatility (standard deviation, Parkinson)
  - Volatility Regime Classification
  - Roll's Model / Effective Spread
  - Volume Profile / POC / Value Area

v15.2: Uses numpy for vectorized math (10-50x faster on price arrays).
"""

from __future__ import annotations

import logging
import math
from collections import Counter, defaultdict
from typing import Any

import numpy as np

from src.utils import clock

logger = logging.getLogger("Microstructure")


# ══════════════════════════════════════════════════════════════════════
# 9. TIME-OF-DAY SEASONALITY
# ══════════════════════════════════════════════════════════════════════


def tod_multiplier(
    night_start_utc: int = 4,
    night_end_utc: int = 10,
    night_factor: float = 0.85,
    day_factor: float = 1.0,
) -> float:
    now = clock.now_utc()
    hour = now.hour
    if night_start_utc <= hour < night_end_utc:
        return night_factor
    return day_factor


def day_of_week_multiplier() -> float:
    """Adjust thresholds by weekday. Weekends typically have lower CS2 volume."""
    now = clock.now_utc()
    weekday = now.weekday()  # 0=Mon, 6=Sun
    if weekday >= 5:   # Saturday, Sunday
        return 0.90    # 10% lower margin - less competition
    return 1.0


# ══════════════════════════════════════════════════════════════════════
# 10. ADVERSE SELECTION (Kyle lambda / Amihud)
# ══════════════════════════════════════════════════════════════════════


def kyle_lambda(
    sales: list[dict[str, Any]],
) -> float | None:
    """
    Kyle's lambda: price impact per unit of signed order flow (oldest-first trades).

    Audit 2026-12-13: was mean(|Δp| / qty) in DOLLARS with no flow sign and no regression,
    so the fixed threshold rejected every item above ~$5. Now the OLS slope through the origin
    of returns on signed flow:
        r_t = (p_t - p_{t-1}) / p_{t-1},   q_t = side_t * qty_t
        λ   = Σ r_t q_t / Σ q_t²
    Scale-free (a fraction per unit of flow). Side is the true aggressor side when known
    (last-sales txOperationType), else the price-vs-running-mid heuristic; trades whose side
    cannot be determined are skipped. Positive λ = buys push the price up (adverse selection).

    Returns None if fewer than 3 signed returns are available.
    """
    from src.analysis.microstructure.volume import _trade_side

    num = 0.0
    den = 0.0
    used = 0
    prev_price: float | None = None
    running_mid = 0.0
    for s in sales:
        price = s.get("price", 0.0)
        qty = s.get("amount", 1)
        if price <= 0 or qty <= 0:
            continue
        side = _trade_side(s, price, running_mid)
        if prev_price is not None and side is not None:
            r = (price - prev_price) / prev_price
            q = side * qty
            num += r * q
            den += q * q
            used += 1
        prev_price = price
        running_mid = running_mid * 0.9 + price * 0.1 if running_mid > 0 else price
    if used < 3 or den <= 0:
        return None
    return round(num / den, 6)


def amihud_illiquidity(
    sales: list[dict[str, Any]],
) -> float | None:
    """
    Amihud illiquidity: mean over days of |daily return| / daily dollar volume.

    Audit 2026-12-13: was mean(|r| / price) per trade (no volume; qty=1), which is just
    inversely proportional to price. Now the standard daily form (Amihud 2002) using trade
    timestamps (seconds, UTC days): the daily close is the last trade of the day, the
    dollar volume is Σ price * qty of that day's trades. Days are compared only when
    consecutive in the data (a gap of days is still one return).

    Returns None without timestamps or with fewer than 2 daily returns.
    """
    days: dict[int, list[tuple[float, float, float]]] = {}
    for s in sales:
        price = s.get("price", 0.0)
        ts = s.get("timestamp")
        qty = s.get("amount", 1)
        if price <= 0 or not ts or qty <= 0:
            continue
        days.setdefault(int(ts // 86400), []).append((float(ts), price, price * qty))
    if len(days) < 3:
        return None
    ordered = [sorted(days[d]) for d in sorted(days)]
    ratios = []
    for prev, cur in zip(ordered, ordered[1:], strict=False):
        prev_close = prev[-1][1]
        close = cur[-1][1]
        dollar_vol = sum(v for _, _, v in cur)
        if prev_close > 0 and dollar_vol > 0:
            ratios.append(abs(close / prev_close - 1.0) / dollar_vol)
    if len(ratios) < 2:
        return None
    return round(sum(ratios) / len(ratios), 8)


def adverse_selection_check(
    sales: list[dict[str, Any]],
    max_kyle: float = 0.05,
    max_amihud: float = 0.10,
) -> tuple[bool, str]:
    """
    Combined adverse selection check.

    Returns (pass, reason).
    """
    lam = kyle_lambda(sales)
    if lam is not None and lam > max_kyle:
        return False, f"Kyle lambda={lam:.4f} exceeds max {max_kyle}"

    illiq = amihud_illiquidity(sales)
    if illiq is not None and illiq > max_amihud:
        return False, f"Amihud={illiq:.6f} exceeds max {max_amihud}"

    return True, "low adverse selection"


# ══════════════════════════════════════════════════════════════════════
# 11. REALIZED VOLATILITY (multiple estimators)
# ══════════════════════════════════════════════════════════════════════


def realized_vol_std(sales: list[dict[str, Any]],
                     annualize_factor: float = 365.0) -> float | None:
    """Standard deviation of trade prices -> annualized vol.
    
    v15.2: Uses numpy for vectorized computation (10-50x faster).
    P2-8: Note: annualize_factor=365 assumes daily observations. For tick data,
    caller should pass sqrt(trades_per_year) for correct annualization.
    """
    prices = [s["price"] for s in sales if s.get("price", 0) > 0]
    if len(prices) < 3:
        return None
    arr = np.array(prices, dtype=np.float64)
    mean = np.mean(arr)
    if mean <= 0:
        return None
    daily_vol = np.std(arr, ddof=1) / mean
    return round(float(daily_vol * math.sqrt(annualize_factor)), 4)


def realized_vol_parkinson(sales: list[dict[str, Any]],
                           annualize_factor: float = 365.0) -> float | None:
    """
    Parkinson high-low range estimator over calendar days, annualised.

    Audit 2026-12-13: the old version split the trades into 5 equal buckets (not days) yet
    annualised with sqrt(365), dropped the last bucket, and returned 0.0 for 5-9 trades.
    Now each UTC day with at least 2 trades (by `timestamp`, seconds) gives one range:
        σ²_day = mean_d( ln(H_d / L_d)² ) / (4 ln 2),   σ_annual = σ_day * sqrt(annualize_factor)
    Note: trade prices bounce between bid and ask, so the range also contains the spread.

    Returns None without timestamps or with fewer than 3 such days.
    """
    days: dict[int, list[float]] = defaultdict(list)
    for s in sales:
        price = s.get("price", 0.0)
        ts = s.get("timestamp")
        if price > 0 and ts:
            days[int(ts // 86400)].append(price)
    estimates = []
    for prices in days.values():
        if len(prices) >= 2:
            hl = math.log(max(prices) / min(prices))
            estimates.append(hl * hl)
    if len(estimates) < 3:
        return None
    mean_sq = sum(estimates) / len(estimates)
    daily_vol = math.sqrt(mean_sq / (4.0 * math.log(2.0)))
    return round(daily_vol * math.sqrt(annualize_factor), 4)


def classify_volatility_regime(annualized_vol: float) -> str:
    """Categorise volatility regime for adaptive thresholds."""
    if annualized_vol < 0.20:
        return "low"
    elif annualized_vol < 0.50:
        return "medium"
    else:
        return "high"


# ══════════════════════════════════════════════════════════════════════
# 12. ROLL'S MODEL / EFFECTIVE SPREAD
# ══════════════════════════════════════════════════════════════════════


def roll_effective_spread(prices: list[float]) -> float | None:
    """
    Roll (1984) model: effective bid-ask spread estimation
    from price-change serial covariance.

    s = 2 x sqrt(-cov(Delta p_t, Delta p_{t-1}))

    Returns None if cov > 0 (no estimable spread).
    
    v15.2: Uses numpy for vectorized covariance computation.
    """
    if len(prices) < 4:
        return None
    arr = np.array(prices, dtype=np.float64)
    dp = np.diff(arr)
    if len(dp) < 3:
        return None
    # Serial covariance: cov(dp[t], dp[t-1])
    cov = np.cov(dp[:-1], dp[1:])[0, 1]
    if cov >= -1e-15:
        return None
    spread = 2.0 * math.sqrt(-cov)
    if spread < 1e-12:
        return None
    return round(spread, 6)


def roll_signal(prices: list[float], best_ask: float) -> str | None:
    """
    Compare Roll-effective-spread to observed spread.

    Returns:
      - "cheap": observed spread << Roll spread -> cheap liquidity
      - "expensive": observed spread >> Roll spread -> overpaying
      - None: inconclusive
    """
    roll = roll_effective_spread(prices)
    if roll is None or roll <= 0:
        return None
    avg_price = sum(prices) / len(prices) if prices else 0
    if avg_price <= 0:
        return None
    obs_spread_pct = (best_ask - avg_price) / avg_price if avg_price > 0 else 0
    # Audit 2026-12-13: Roll (1984) s = 2*sqrt(-cov) is the full effective spread, while
    # best_ask - average trade price is about half a spread: compare like with like.
    roll_spread_pct = (roll / 2.0) / avg_price
    if obs_spread_pct < roll_spread_pct * 0.7:
        return "cheap"
    if obs_spread_pct > roll_spread_pct * 1.5:
        return "expensive"
    return None


# ══════════════════════════════════════════════════════════════════════
# 13. VOLUME PROFILE / POC
# ══════════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════════
# 13a. BOLLINGER BANDS (Volatility Envelope / Mean Reversion)
# ══════════════════════════════════════════════════════════════════════


def bollinger_bands(
    prices: list[float],
    period: int = 20,
    num_std: float = 2.0,
) -> tuple[float, float, float] | None:
    """
    Bollinger Bands: MA(N) ± K × σ(N).

    Reference: Bollinger (2002) "Bollinger on Bollinger Bands"

    Args:
        prices: Price series (oldest first).
        period: Lookback period (default 20).
        num_std: Number of standard deviations (default 2.0).

    Returns:
        (upper, middle, lower) or None if insufficient data.
    """
    if len(prices) < period:
        return None

    recent = prices[-period:]
    arr = np.array(recent, dtype=np.float64)
    middle = float(np.mean(arr))
    # Audit 2026-12-13: Bollinger (2002) uses the population sigma of the N-period window (ddof=0).
    std = float(np.std(arr, ddof=0))

    upper = middle + num_std * std
    lower = middle - num_std * std
    return round(upper, 4), round(middle, 4), round(lower, 4)


def bollinger_pctb(
    prices: list[float],
    current_price: float,
    period: int = 20,
    num_std: float = 2.0,
) -> float | None:
    """
    %B: Where current price sits within Bollinger Bands.

    %B < 0   = below lower band (oversold / potential buy)
    %B = 0.5 = at middle band
    %B > 1.0 = above upper band (overbought / avoid)

    Returns:
        %B value or None if bands can't be computed.
    """
    bands = bollinger_bands(prices, period, num_std)
    if bands is None:
        return None
    upper, _, lower = bands
    band_width = upper - lower
    if band_width < 1e-10:
        return 0.5
    return round((current_price - lower) / band_width, 4)


def bollinger_bandwidth(
    prices: list[float],
    period: int = 20,
    num_std: float = 2.0,
) -> float | None:
    """
    Bandwidth: (Upper - Lower) / Middle.

    Low bandwidth (< 0.02) = squeeze → expect breakout.
    High bandwidth (> 0.10) = expanded → expect contraction.

    Returns:
        Bandwidth ratio or None.
    """
    bands = bollinger_bands(prices, period, num_std)
    if bands is None:
        return None
    upper, middle, lower = bands
    if middle < 1e-10:
        return None
    return round((upper - lower) / middle, 4)


def bollinger_squeeze_signal(
    prices: list[float],
    period: int = 20,
    num_std: float = 2.0,
    squeeze_threshold: float = 0.02,
) -> str:
    """
    Detect Bollinger Band squeeze (volatility contraction).

    Returns:
        "squeeze"   — bandwidth < threshold, breakout imminent
        "expanded"  — bandwidth > 3x threshold, expect contraction
        "normal"    — typical volatility
    """
    bw = bollinger_bandwidth(prices, period, num_std)
    if bw is None:
        return "normal"
    if bw < squeeze_threshold:
        return "squeeze"
    elif bw > squeeze_threshold * 3:
        return "expanded"
    return "normal"


def volume_profile_poc(
    sales: list[dict[str, Any]],
    num_buckets: int = 10,
) -> float | None:
    """
    Point of Control - the price level with the highest trade volume.

    Returns POC price or None if insufficient data.
    """
    prices = [s["price"] for s in sales if s.get("price", 0) > 0]
    if len(prices) < 5:
        return None
    p_min, p_max = min(prices), max(prices)
    if p_max <= p_min:
        return round(p_min, 4)
    bucket_width = (p_max - p_min) / num_buckets
    if bucket_width <= 0:
        return round(prices[0], 4)
    counts = Counter()
    for p in prices:
        bucket = int((p - p_min) / bucket_width)
        bucket = min(num_buckets - 1, max(0, bucket))
        bucket_center = p_min + (bucket + 0.5) * bucket_width
        counts[round(bucket_center, 2)] += 1
    if not counts:
        return None
    return counts.most_common(1)[0][0]


def volume_profile_value_area(
    sales: list[dict[str, Any]],
    value_area_pct: float = 0.70,
    num_buckets: int = 10,
) -> tuple[float, float, float] | None:
    """
    Value Area - the price range containing value_area_pct% of total volume.
    Returns (VALUE_AREA_HIGH, POC, VALUE_AREA_LOW) or None.
    """
    poc = volume_profile_poc(sales, num_buckets)
    if poc is None:
        return None
    prices = [s["price"] for s in sales if s.get("price", 0) > 0]
    p_min, p_max = min(prices), max(prices)
    if p_max <= p_min:
        return (p_max, poc, p_min)
    bucket_width = (p_max - p_min) / num_buckets
    bucket_vols: dict[float, int] = defaultdict(int)
    for p in prices:
        bucket = int((p - p_min) / bucket_width)
        bucket = min(num_buckets - 1, max(0, bucket))
        center = round(p_min + (bucket + 0.5) * bucket_width, 2)
        bucket_vols[center] += 1
    total_vol = sum(bucket_vols.values())
    target_vol = total_vol * value_area_pct
    sorted_buckets = sorted(bucket_vols.items(), key=lambda x: x[0])
    # Expand from POC outward
    poc_idx = next((i for i, (c, _) in enumerate(sorted_buckets) if abs(c - poc) < bucket_width * 0.6), len(sorted_buckets) // 2)
    cum_vol = bucket_vols.get(sorted_buckets[poc_idx][0], 0)
    lo_idx = hi_idx = poc_idx
    while cum_vol < target_vol and (lo_idx > 0 or hi_idx < len(sorted_buckets) - 1):
        if lo_idx > 0:
            lo_idx -= 1
            cum_vol += sorted_buckets[lo_idx][1]
            if cum_vol >= target_vol:
                break
        if hi_idx < len(sorted_buckets) - 1:
            hi_idx += 1
            cum_vol += sorted_buckets[hi_idx][1]
    vah = sorted_buckets[hi_idx][0]
    val = sorted_buckets[lo_idx][0]
    return (vah, poc, val)
