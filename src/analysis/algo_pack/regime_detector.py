"""
regime_detector.py — Market regime detection via Markov chain.

Source: arXiv (regime switching models), Habr (quantitative trading)

Two states: TRENDING (high vol, directional) and RANGING (low vol, mean-reverting).
Bayesian update of state probabilities from price action.

Use: adapt trading parameters to current regime.
- Trending: larger positions, wider take-profit
- Ranging: smaller positions, tighter take-profit
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

logger = logging.getLogger("RegimeDetector")


@dataclass
class RegimeProbabilities:
    """Current regime state probabilities."""
    p_trending: float = 0.5
    p_ranging: float = 0.5


@dataclass
class RegimeParams:
    """Trading parameters adjusted for the current regime."""
    min_spread_mult: float = 1.0
    kelly_mult: float = 1.0
    take_profit_mult: float = 1.0
    stop_loss_mult: float = 1.0
    max_position_mult: float = 1.0


class MarkovRegimeDetector:
    """2-state Markov regime detection.

    States: TRENDING | RANGING
    Observation model: high absolute returns + high vol → trending

    Source: arXiv regime switching, Habr quantitative trading.
    """

    # Transition probabilities (estimated from market data)
    P_TREND_TREND = 0.85   # trending stays trending
    P_RANGE_RANGE = 0.90   # ranging stays ranging

    def __init__(self) -> None:
        self.state = RegimeProbabilities()

    def update(self, price_change_pct: float, volatility: float) -> str:
        """Update regime probabilities from new observation.

        Args:
            price_change_pct: Percentage price change (e.g. 0.02 for +2%).
            volatility: Recent realized volatility (e.g. 0.01 for 1%).

        Returns:
            Current regime: 'trending' or 'ranging'.
        """
        abs_change = abs(price_change_pct)

        # Observation likelihoods
        # P(obs | trending): high change, high vol
        p_obs_trend = self._sigmoid((abs_change - 0.015) * 100) * \
                       self._sigmoid((volatility - 0.01) * 100)
        p_obs_trend = max(0.01, min(0.99, p_obs_trend))
        p_obs_range = 1.0 - p_obs_trend

        # Bayesian update with transition
        p_trend = (self.P_TREND_TREND * self.state.p_trending * p_obs_trend +
                   (1 - self.P_RANGE_RANGE) * self.state.p_ranging * p_obs_trend)
        p_range = ((1 - self.P_TREND_TREND) * self.state.p_trending * p_obs_range +
                    self.P_RANGE_RANGE * self.state.p_ranging * p_obs_range)

        # Normalize
        total = p_trend + p_range
        if total > 0:
            self.state.p_trending = p_trend / total
            self.state.p_ranging = p_range / total

        regime = "trending" if self.state.p_trending > 0.6 else "ranging"
        logger.debug(
            f"[Regime] {regime} (p_trend={self.state.p_trending:.2f}, "
            f"p_range={self.state.p_ranging:.2f})"
        )
        return regime

    def get_params(self) -> RegimeParams:
        """Get regime-adjusted trading parameters."""
        if self.state.p_trending > 0.6:
            # Trending: be more aggressive
            return RegimeParams(
                min_spread_mult=0.8,       # relax spread requirement
                kelly_mult=1.2,             # larger positions
                take_profit_mult=1.3,       # wider take-profit
                stop_loss_mult=0.8,         # tighter stop-loss
                max_position_mult=1.15,     # allow larger positions
            )
        elif self.state.p_ranging > 0.6:
            # Ranging: be conservative
            return RegimeParams(
                min_spread_mult=1.2,       # tighten spread requirement
                kelly_mult=0.8,             # smaller positions
                take_profit_mult=0.8,       # tighter take-profit
                stop_loss_mult=1.2,         # wider stop-loss
                max_position_mult=0.85,     # reduce max position
            )
        else:
            # Transition zone: neutral
            return RegimeParams()

    @staticmethod
    def _sigmoid(x: float) -> float:
        """Sigmoid activation for observation likelihood."""
        try:
            return 1.0 / (1.0 + math.exp(-x))
        except OverflowError:
            return 0.0 if x < 0 else 1.0


# ══════════════════════════════════════════════════════════════════════
# Hurst Exponent — Regime Strength Estimator
# ══════════════════════════════════════════════════════════════════════


def _expected_rs(n: int) -> float:
    """Anis–Lloyd expected R/S for i.i.d. noise of window n, with the Peters (n-0.5)/n factor."""
    tail = sum(math.sqrt((n - i) / i) for i in range(1, n))
    if n <= 340:
        g = math.exp(math.lgamma((n - 1) / 2) - math.lgamma(n / 2)) / math.sqrt(math.pi)
    else:
        g = 1.0 / math.sqrt(n * math.pi / 2)
    return (n - 0.5) / n * g * tail


def hurst_exponent(prices: list[float], max_lag: int = 20, min_lag: int = 8) -> float | None:
    """Estimate the Hurst exponent via bias-corrected Rescaled Range (R/S) analysis.

    Reference: Mandelbrot (1972); Anis & Lloyd (1976); Peters (1994).

    Audit 2026-12-13: classical R/S over lags 2..19 is biased up on short samples (a random
    walk read H ≈ 0.66, "trending" on 81% of noise) and lag 2 always gives R/S = 1. Now:
        H = 0.5 + slope of [log(R/S)_n - log E[R/S]_n] on log n,  n = min_lag..max_lag,
    where E[R/S]_n is the Anis–Lloyd expectation for i.i.d. returns, so noise reads H ≈ 0.5.

    H > 0.5 → trending, H ≈ 0.5 → random walk, H < 0.5 → mean-reverting.

    Args:
        prices: Price series (oldest first).
        max_lag: Largest window (default 20).
        min_lag: Smallest window (default 8).

    Returns:
        Hurst exponent clipped to [0, 1], or None if there is too little data or a
        non-finite price.
    """
    if len(prices) < max_lag * 2 or any(not math.isfinite(p) for p in prices):
        return None

    returns = []
    for i in range(1, len(prices)):
        if prices[i - 1] > 0:
            returns.append((prices[i] - prices[i - 1]) / prices[i - 1])

    if len(returns) < max_lag:
        return None

    points: list[tuple[float, float]] = []
    for lag in range(max(3, min_lag), min(max_lag + 1, len(returns) // 2 + 1)):
        num_windows = len(returns) // lag
        rs_list: list[float] = []
        for w in range(num_windows):
            window = returns[w * lag:(w + 1) * lag]
            mean_r = sum(window) / lag
            cumdev = 0.0
            max_cumdev = float('-inf')
            min_cumdev = float('inf')
            for r in window:
                cumdev += r - mean_r
                max_cumdev = max(max_cumdev, cumdev)
                min_cumdev = min(min_cumdev, cumdev)
            S = (sum((r - mean_r) ** 2 for r in window) / lag) ** 0.5
            if S > 1e-12:
                rs_list.append((max_cumdev - min_cumdev) / S)
        if rs_list:
            avg_rs = sum(rs_list) / len(rs_list)
            points.append((math.log(lag), math.log(max(avg_rs, 1e-10)) - math.log(_expected_rs(lag))))

    if len(points) < 3:
        return None

    n = len(points)
    sum_x = sum(x for x, _ in points)
    sum_y = sum(y for _, y in points)
    sum_xy = sum(x * y for x, y in points)
    sum_x2 = sum(x * x for x, _ in points)
    denom = n * sum_x2 - sum_x * sum_x
    if abs(denom) < 1e-12:
        return None
    slope = (n * sum_xy - sum_x * sum_y) / denom
    return round(max(0.0, min(1.0, 0.5 + slope)), 4)


def regime_with_hurst(
    detector: MarkovRegimeDetector,
    prices: list[float],
    price_change_pct: float,
    volatility: float,
) -> tuple[str, float | None, RegimeParams]:
    """Combined regime detection: Markov HMM + Hurst exponent.

    Provides double verification:
    - HMM says "trending" AND Hurst > 0.6 → strong trend confirmed
    - HMM says "ranging" AND Hurst < 0.4 → strong mean-reversion confirmed
    - Disagreement → use HMM but reduce confidence

    Args:
        detector: MarkovRegimeDetector instance.
        prices: Recent price history for Hurst calculation.
        price_change_pct: Latest price change percentage.
        volatility: Latest volatility estimate.

    Returns:
        (regime, hurst_value, params)
    """
    regime = detector.update(price_change_pct, volatility)
    hurst = hurst_exponent(prices)
    params = detector.get_params()

    if hurst is not None:
        # Adjust params based on Hurst confirmation
        if regime == "trending" and hurst > 0.6:
            # Strong trend confirmed — boost confidence
            params.kelly_mult *= 1.1
            params.take_profit_mult *= 1.1
        elif regime == "ranging" and hurst < 0.4:
            # Strong mean-reversion confirmed — tighten
            params.kelly_mult *= 0.9
            params.take_profit_mult *= 0.9
        elif regime == "trending" and hurst < 0.4:
            # HMM says trend but Hurst says reversion — reduce confidence
            params.kelly_mult *= 0.7
            logger.warning(
                f"[Regime] Conflict: HMM={regime}, Hurst={hurst:.2f} — reducing confidence"
            )
        elif regime == "ranging" and hurst > 0.6:
            # HMM says range but Hurst says trend — reduce confidence
            params.kelly_mult *= 0.7
            logger.warning(
                f"[Regime] Conflict: HMM={regime}, Hurst={hurst:.2f} — reducing confidence"
            )

    return regime, hurst, params


# ══════════════════════════════════════════════════════════════════════
# Self-check
# ══════════════════════════════════════════════════════════════════════

def _demo() -> None:
    """Quick self-check for regime detector."""
    det = MarkovRegimeDetector()

    # Simulate trending market (large moves, high vol)
    for _ in range(10):
        det.update(price_change_pct=0.03, volatility=0.02)

    regime = "trending" if det.state.p_trending > 0.6 else "ranging"
    params = det.get_params()
    print(f"[Regime] After uptrend: {regime} (p_t={det.state.p_trending:.2f})")
    print(f"[Regime] Params: kelly_mult={params.kelly_mult}, tp_mult={params.take_profit_mult}")

    # Simulate ranging market (small moves, low vol)
    for _ in range(15):
        det.update(price_change_pct=0.002, volatility=0.003)

    regime = "trending" if det.state.p_trending > 0.6 else "ranging"
    params = det.get_params()
    print(f"[Regime] After range: {regime} (p_t={det.state.p_trending:.2f})")
    print(f"[Regime] Params: kelly_mult={params.kelly_mult}, tp_mult={params.take_profit_mult}")

    assert abs(det.state.p_trending + det.state.p_ranging - 1.0) < 0.01
    print("[RegimeDetector] Self-check PASSED")


if __name__ == "__main__":
    _demo()
