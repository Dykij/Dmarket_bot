"""Report fixes: M2 interval with the market inside (rho of raw returns), and no empty 100-cheapest line for C."""

from __future__ import annotations

import numpy as np

from backtest import price_dispersion as pd
from backtest import signal_metrics as sm

DAY = 86400
T0 = 1_797_703_800


def _trade(title: str, buy: float, sell: float, market: float | None) -> dict:
    return {"title": title, "buy_price": buy, "sell_price": sell, "fee_rate": 0.02,
            "acquired_at": 0.0, "exit_ts": 100, "market_return": market}


def test_a_run_without_buy_trades_gets_no_cheapest_line() -> None:
    """Variant C writes no buy_trades, so the 100-cheapest line would be empty: it is marked, not printed as zero."""
    trades = [_trade(f"T{i}", 1.0, 1.1, 0.0) for i in range(200)]
    run = {"no_capital_limit": True, "closed_trades": trades, "open_positions": []}
    rep = sm.build_signal_report({"C": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0, n_boot=100)
    assert rep["reachable_by_the_bot_descriptive"]["C"] == {
        "not_computed": "this variant writes no buy_trades, so no scan_rank"}


def test_m2_interval_uses_rho_of_raw_returns() -> None:
    """M2 is not market-relative: its interval must be at least as wide with the raw rho as with rho 0."""
    trades = [_trade(f"T{i}", 1.0, 1.1 + 0.001 * i, 0.0) for i in range(100)]
    narrow = sm.evaluate_metric(trades, "M2", None, rho=0.0, n_boot=500)
    wide = sm.evaluate_metric(trades, "M2", None, rho=0.5, n_boot=500)
    assert wide["ci_high"] - wide["ci_low"] > narrow["ci_high"] - narrow["ci_low"]


def _common_move_prices(titles: int = 10, days: int = 30) -> pd.Prices:
    """Every title moves with one common random walk: the market. Excess returns hide it, raw ones show it."""
    rng = np.random.default_rng(3)
    market = np.cumsum(rng.normal(0.0, 0.05, days + 1))
    prices: pd.Prices = {}
    for i in range(titles):
        base = 5.0 + i  # same price group for all: 2 to 5 USD, group edges are at 2, 5, 10
        prices[f"T{i}"] = {T0 + k * DAY: base * float(np.exp(market[k])) for k in range(days + 1)}
    return prices


def test_rho_of_raw_returns_sees_the_common_market_move() -> None:
    prices = _common_move_prices()
    est = pd.estimate(prices, T0)
    assert est["rho_raw"] is not None and est["rho"] is not None
    assert est["rho_raw"] > 0.5  # the market is in every raw return
    assert est["rho"] < 0.1  # without the market the titles are unrelated
