"""
ranking.py — Volume-weighted spread ranking (standalone, extracted from filter.py).

v14.6: Commission optimizer — boosts score for low-fee items.
v15.8: Algo-pack integration — trend strength (LIS) and regime-adjusted scoring.
"""

from __future__ import annotations

import math
import logging
from typing import Any
from src.utils.units import cents_to_usd

logger = logging.getLogger(__name__)

from src.config import Config  # noqa: E402
from src.core.target_sniping.item_utils import get_item_title  # noqa: E402


# Singleton regime detector (shared across ranking calls = one market time series)
_regime_detector = None
_trend_cache: dict[str, float] = {}
# Audit 2026-12-13: best_ask per title from the previous ranking call (market price changes)
_prev_best_ask: dict[str, float] = {}
_market_changes: list[float] = []  # recent market median changes (newest last)
_MIN_REGIME_OBS = 5  # titles with a previous ask needed to update the regime
_VOL_WINDOW = 20  # market changes used for realized volatility


def _get_regime_detector():
    """Lazy-init regime detector singleton."""
    global _regime_detector
    if _regime_detector is None:
        try:
            from src.analysis.algo_pack.regime_detector import MarkovRegimeDetector
            _regime_detector = MarkovRegimeDetector()
        except Exception as e:
            logger.warning(f"[RANKING] Init MarkovRegimeDetector: {e}")
    return _regime_detector
def _get_effective_min_spread() -> float:
    effective_min_spread = Config.INTRA_MIN_SPREAD_PCT
    if Config.SEASONAL_TIMING_ENABLED:
        try:
            from src.analysis.seasonal import get_timing_multiplier
            effective_min_spread *= get_timing_multiplier()
        except Exception as e:
            logger.warning(f"[RANKING] get_timing_multiplier: {e}")
    return effective_min_spread


def reset_regime_state() -> None:
    """Forget the regime detector and previous asks (tests, new backtest run)."""
    global _regime_detector
    _regime_detector = None
    _prev_best_ask.clear()
    _market_changes.clear()


def _update_market_regime(agg_prices: dict[str, dict[str, Any]]) -> float:
    """Audit 2026-12-13: one market observation per ranking call.

    Was: every item's (bid - ask) / ask fed in turn, in item order (a spread, not a price
    change; order-dependent; never reset). Now: the market change = median change of
    best_ask since the previous call across all titles; volatility = population std of the
    last _VOL_WINDOW market changes (|change| while fewer than 2). Same input sequence ->
    same regime, whatever the item order. Returns the min-spread multiplier.
    """
    import statistics

    detector = _get_regime_detector()
    try:
        # Changes only against the previous call (one-step horizon); titles missing now are
        # forgotten, so the dict holds at most one call's titles.
        changes: list[float] = []
        current: dict[str, float] = {}
        for title in sorted(agg_prices):
            ask = float((agg_prices.get(title) or {}).get("best_ask") or 0.0)
            if ask <= 0:
                continue
            current[title] = ask
            prev = _prev_best_ask.get(title)
            if prev is not None and prev > 0:
                changes.append((ask - prev) / prev)
        _prev_best_ask.clear()
        _prev_best_ask.update(current)

        if detector is None:
            return 1.0
        if len(changes) >= _MIN_REGIME_OBS:
            med = statistics.median(changes)
            _market_changes.append(med)
            del _market_changes[:-_VOL_WINDOW]
            vol = statistics.pstdev(_market_changes) if len(_market_changes) >= 2 else abs(med)
            _ = detector.update(med, vol)
        return detector.get_params().min_spread_mult
    except Exception as e:
        logger.warning(f"[RANKING] regime update: {e}")
        return 1.0


def _calculate_base_score(
    best_bid: float,
    best_ask: float,
    ask_count: int,
    bid_count: int,
    title: str,
) -> float | None:
    # Cost to sell + cash out. Reduced-fee items cost less and therefore score higher.
    from src.utils.fee_utils import get_total_fee_rate, sale_time_after_lock
    fee_estimate = get_total_fee_rate(title, best_bid, sale_time_after_lock())

    net_margin = (best_bid * (1.0 - fee_estimate) - best_ask) / best_ask
    if net_margin <= 0:
        return None

    volume = ask_count + bid_count
    liquidity = math.sqrt(max(volume, 1))
    # Score = expected net margin × liquidity. Items with no volume still
    # score margin × 1, but liquidity is strongly preferred.
    score = net_margin * liquidity
    return score


def _apply_score_modifiers(
    score: float,
    title: str,
    best_ask: float,
    price_histories: dict[str, list[float]] | None
) -> float:
    # v14.6: Filler skin boost — higher demand = faster resale
    if Config.FILLER_TRACKING_ENABLED:
        try:
            from src.analytics.filler_tracker import is_filler
            if is_filler(title):
                score *= 1.08  # +8% for filler skins (faster turnover)
        except Exception as e:
            logger.warning(f"[RANKING] filler_tracker: {e}")

    # v15.8: Trend boost — items in uptrend get +10% score (LIS algorithm)
    if price_histories and title in price_histories:
        try:
            from src.analysis.algo_pack.trend_strength import trend_strength as _ts
            ts = _ts(price_histories[title])
            if ts > 0.6:
                score *= 1.10  # +10% for uptrend
            elif ts < 0.3:
                score *= 0.85  # -15% for downtrend
        except Exception as e:
            logger.warning(f"[RANKING] trend_strength: {e}")

    # v15.9: Bollinger Squeeze — volatility contraction = breakout imminent
    if price_histories and title in price_histories:
        try:
            from src.analysis.microstructure.volatility import (
                bollinger_pctb,
                bollinger_squeeze_signal,
            )
            ph = price_histories[title]
            if len(ph) >= 20:
                squeeze = bollinger_squeeze_signal(ph, period=20, squeeze_threshold=0.02)
                pctb = bollinger_pctb(ph, best_ask, period=20)

                if squeeze == "squeeze":
                    # Squeeze detected — breakout imminent
                    if pctb is not None and pctb < 0.3:
                        # Price near lower band + squeeze = potential upside breakout
                        score *= 1.15  # +15% for squeeze near support
                    else:
                        score *= 1.08  # +8% for squeeze (direction unknown)
                elif squeeze == "expanded":
                    # Bands expanded — volatility contracting expected
                    score *= 0.95  # -5% for expanded bands

                # %B signal: oversold = boost, overbought = penalize
                if pctb is not None:
                    if pctb < 0.0:
                        score *= 1.10  # +10% for oversold (below lower band)
                    elif pctb > 1.0:
                        score *= 0.85  # -15% for overbought (above upper band)
        except Exception as e:
            logger.warning(f"[RANKING] volatility_bands: {e}")

    # v15.9: Hurst Exponent — regime strength confirmation
    if price_histories and title in price_histories:
        try:
            from src.analysis.algo_pack.regime_detector import hurst_exponent
            ph = price_histories[title]
            if len(ph) >= 40:
                hurst = hurst_exponent(ph, max_lag=20)
                if hurst is not None:
                    if hurst > 0.6:
                        # Strong trend — boost trend-following score
                        score *= 1.08  # +8% for trending regime
                    elif hurst < 0.4:
                        # Mean-reverting — boost reversion score
                        score *= 1.05  # +5% for mean-reversion regime
        except Exception as e:
            logger.warning(f"[RANKING] hurst_exponent: {e}")

    return score


def rank_candidates_by_spread(
    items: list[dict[str, Any]],
    agg_prices: dict[str, dict[str, Any]],
    max_price_usd: float | None = None,
    price_histories: dict[str, list[float]] | None = None,
    regime_prices: dict[str, dict[str, Any]] | None = None,
) -> list[tuple[str, float]]:
    """
    v12.7: Rank items by volume-weighted spread score (P2-3).

    Formula: score = net margin after the sell and withdrawal fees * sqrt(ask_count + bid_count)
    The margin is measured from the ask, after the sell and withdrawal fees: the bot buys at the
    ask and sells into the bid.
    This prioritizes items with both good spread AND reasonable volume,
    avoiding low-liquidity items that are hard to sell.

    The margin uses the real sell fee of each title (fee_utils), so reduced-fee
    items rank higher.

    v15.8: Trend boost — items in uptrend get +10% score boost (LIS).
           Regime-adjusted spread threshold (Markov detector).

    Returns: [(title, score), ...] sorted best-score first.
    Items with no agg_prices entry or zero bid/ask are filtered out.

    max_price_usd: optional cap to exclude items too expensive for our
    balance (avoids wasting oracle quota on $1000 Karambits when balance
    is $43.91).

    price_histories: optional dict {title: [prices...]} for trend analysis.

    regime_prices: prices the market regime is measured on, agg_prices by default.
    """
    ranked: list[tuple[str, float]] = []
    regime_mult = _update_market_regime(agg_prices if regime_prices is None else regime_prices)
    for it in items:
        title = get_item_title(it)
        if not title:
            continue
        if max_price_usd is not None:
            base_price_cents = int(
                it.get("priceCents", 0)
                or it.get("price", {}).get("USD", 0)
            )
            base_price = cents_to_usd(base_price_cents)
            if base_price > max_price_usd:
                continue
        agg = agg_prices.get(title, {})
        best_bid = agg.get("best_bid", 0.0) or 0.0
        best_ask = agg.get("best_ask", 0.0) or 0.0
        ask_count = agg.get("ask_count", 0) or 0
        bid_count = agg.get("bid_count", 0) or 0
        if best_bid <= 0 or best_ask <= 0:
            continue

        effective_min_spread = _get_effective_min_spread()

        # ВАЖНО: spread = best_bid - best_ask (НЕ best_ask - best_bid).
        # Стратегия "Target Sniping": бот покупает по best_ask, продаёт мгновенно
        # в существующий best_bid target. Эмпирически подтверждено на 826k
        # исторических наблюдений (2026-09-03): только 3240 из них показывают
        # прибыльный best_bid > best_ask после комиссии — редкие, но реальные
        # моменты рыночной неэффективности. Если это выглядит "неправильно"
        # интуитивно (ask обычно > bid в здоровом рынке) — это НАМЕРЕННО,
        # не баг. НЕ меняй направление без повторной эмпирической проверки,
        # см. историю коммита, откатившего этот фикс: 7b27593.
        spread = best_bid - best_ask
        spread_pct = spread / best_ask if best_ask > 0 else 0.0
        if spread_pct < float(effective_min_spread) / 100.0 * regime_mult:
            continue

        score = _calculate_base_score(best_bid, best_ask, ask_count, bid_count, title)
        if score is None:
            continue

        score = _apply_score_modifiers(score, title, best_ask, price_histories)

        ranked.append((title, score))
    ranked.sort(key=lambda x: x[1], reverse=True)
    return ranked
