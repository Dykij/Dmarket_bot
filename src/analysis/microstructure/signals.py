"""
signals.py — Composite trading signals for DMarket (v14.3).

Functions:
  - Composite Buy Score (weighted combination of all signals)
"""

from __future__ import annotations


# ══════════════════════════════════════════════════════════════════════
# 15. COMPOSITE SCORE (weighted combination of all signals)
# ══════════════════════════════════════════════════════════════════════


def composite_buy_score(
    best_ask: float, best_bid: float,
    ask_count: int, bid_count: int,
    obi: float, ofi: int | None,
    cvd: float, vpin_val: float,
    vwap_discount: float,
    adverse_pass: bool | None,
    vol_regime: str,
    kyle_lam: float | None = None,
    hawkes_activity: str = "normal",
    bollinger_squeeze: str = "normal",
    bollinger_pctb: float = 0.5,
    dema_crossover: str = "neutral",
    macd_signal_val: str = "neutral",
    hurst_exponent: float | None = None,
    hmm_regime: str = "",
) -> tuple[float, dict[str, float]]:
    """
    Weighted composite score for ranking candidates.

    Returns (total_score, component_scores).
    Higher = better buy opportunity.

    2026-12-14: a signal without data (ofi=None, adverse_pass=None, kyle_lam=None,
    hurst_exponent=None, hmm_regime="") is left out of `components` and the score is the
    weighted mean over the components present; before, missing data scored 0.0 or a fixed
    0.5 and dragged the score (research/dmarket-backtest-plan-2026-12-14.md, Q3).

    Score components (each 0..1):
      - spread_quality: how wide is the bid-ask spread relative to ask
      - obi_signal: buyer pressure
      - ofi_signal: growing demand
      - cvd_bullish: CVD positive (accumulation)
      - vpin_safe: low adverse selection
      - vwap_undervalued: discount to VWAP
      - adverse_clean: low market impact
      - vol_ok: not in high-vol regime
      - hawkes_ok: not in frenzy (ажиотаж)
      - bollinger: squeeze + %B signal
      - dema: DEMA crossover direction
      - macd: MACD momentum
      - hurst: regime strength
    """
    components: dict[str, float] = {}

    # Spread quality (0..1) — how narrow is the spread?
    # 0.15 = 15% spread → score 0.0; smaller spread → higher score
    # Negative spread (bid > ask = arbitrage) → clamp to 1.0
    spread_pct = (best_ask - best_bid) / max(best_ask, 0.01)
    components["spread"] = min(1.0, max(0.0, 1.0 - spread_pct / 0.15))

    # OBI (0..1), already in [-1,1] range; map to 0..1
    components["obi"] = (obi + 1.0) / 2.0

    # OFI (0..1)
    if ofi is not None:
        components["ofi"] = min(1.0, max(0.0, (ofi + 20) / 40.0))

    # CVD (0..1)
    components["cvd"] = min(1.0, max(0.0, (cvd + 10) / 20.0))

    # VPIN inverted: low VPIN = good
    components["vpin"] = 1.0 - min(1.0, vpin_val)

    # VWAP discount (0..1)
    components["vwap"] = min(1.0, vwap_discount / 0.15)

    # Adverse selection (0 or 1); None = the check did not run
    if adverse_pass is not None:
        components["adverse"] = 1.0 if adverse_pass else 0.0

    # Volatility regime (0..1)
    vol_scores = {"low": 1.0, "medium": 0.7, "high": 0.3}
    components["vol_regime"] = vol_scores.get(vol_regime, 0.5)

    # Kyle lambda inversion (0..1): lower lambda = higher score
    if kyle_lam is not None:
        components["kyle"] = 1.0 - min(1.0, max(0.0, kyle_lam) / 0.10)

    # ═══════════════════════════════════════════════════════════════════
    # v15.9: NEW ALGORITHM COMPONENTS
    # ═══════════════════════════════════════════════════════════════════

    # Hawkes activity (0..1): quiet=1.0, normal=0.8, elevated=0.4, frenzy=0.0
    hawkes_scores = {"quiet": 1.0, "normal": 0.8, "elevated": 0.4, "frenzy": 0.0}
    components["hawkes"] = hawkes_scores.get(hawkes_activity, 0.5)

    # Bollinger Bands (0..1): squeeze near support = high, overbought = low
    if bollinger_squeeze == "squeeze":
        if bollinger_pctb < 0.3:
            components["bollinger"] = 0.9  # squeeze near lower band
        else:
            components["bollinger"] = 0.7  # squeeze, direction unknown
    elif bollinger_pctb < 0.0:
        components["bollinger"] = 0.8  # oversold
    elif bollinger_pctb > 1.0:
        components["bollinger"] = 0.2  # overbought
    else:
        components["bollinger"] = 0.5  # neutral

    # DEMA Crossover (0..1): bullish=1.0, neutral=0.5, bearish=0.0
    dema_scores = {"bullish": 1.0, "neutral": 0.5, "bearish": 0.0}
    components["dema"] = dema_scores.get(dema_crossover, 0.5)

    # MACD (0..1): bullish=1.0, neutral=0.5, bearish=0.0
    macd_scores = {"bullish": 1.0, "neutral": 0.5, "bearish": 0.0}
    components["macd"] = macd_scores.get(macd_signal_val, 0.5)

    # Hurst Exponent (0..1): trending (>0.6)=0.8, random=0.5, mean-reverting (<0.4)=0.7
    if hurst_exponent is not None:
        if hurst_exponent > 0.6:
            components["hurst"] = 0.8  # trending — good for momentum
        elif hurst_exponent < 0.4:
            components["hurst"] = 0.7  # mean-reverting — good for reversion
        else:
            components["hurst"] = 0.5  # random walk

    # HMM Regime (0..1): BULL=0.9, RECOVERY=0.7, BEAR=0.3, CRISIS=0.0
    # Source: Hamilton (1989) regime switching models
    hmm_scores = {
        "BULL": 0.9,
        "RECOVERY": 0.7,
        "BEAR": 0.3,
        "CRISIS": 0.0,
    }
    if hmm_regime:
        components["hmm_regime"] = hmm_scores.get(hmm_regime, 0.5)

    weights = {
        "spread": 2.0,
        "obi": 1.5,
        "ofi": 1.0,
        "cvd": 0.5,
        "vpin": 1.0,
        "vwap": 1.0,
        "adverse": 2.0,
        "vol_regime": 0.5,
        "kyle": 1.0,
        # v15.9: New algorithm weights
        "hawkes": 1.5,      # High weight — ажиотаж detection is critical
        "bollinger": 1.0,   # Medium weight — squeeze/overbought detection
        "dema": 0.8,        # Medium weight — crossover confirmation
        "macd": 0.8,        # Medium weight — momentum confirmation
        "hurst": 0.5,       # Low weight — informational (regime strength)
        "hmm_regime": 1.5,  # High weight — regime detection is critical for risk
    }

    # Weighted mean over the components that have data (missing ones are not scored).
    weighted_sum = sum(components[k] * weights[k] for k in weights if k in components)
    total_weight = sum(weights[k] for k in weights if k in components)
    total_score = weighted_sum / max(total_weight, 0.01)

    return round(total_score, 4), components
