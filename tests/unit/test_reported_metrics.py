"""Logged and reported metrics: first OFI, hold time, Sortino, HMM audit line."""

from __future__ import annotations

import json
import logging
import math
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.analytics.self_reflection import SelfReflectionEngine, TradeRecord
from src.config import Config
from src.core.target_sniping import cycle_orchestrator as orch_mod
from src.core.target_sniping import microstructure_pipeline as pipe
from src.db.profit_tracker import ProfitTrackerDB


async def test_first_scan_logs_no_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    logged: list[float] = []

    async def run(fn, *args):
        return fn(*args)

    db = SimpleNamespace(run_in_thread=run, log_decision=lambda *a: logged.append(json.loads(a[3])["ofi"]))
    monkeypatch.setattr(orch_mod, "price_db", db)
    monkeypatch.setattr(Config, "DEMAND_STRATEGY_ENABLED", True)
    bot = SimpleNamespace()
    for bids in (30, 10):  # OBI 0.5, then 0.0
        quote = {"best_bid": 9.0, "best_ask": 10.0, "bid_count": bids, "ask_count": 10}
        await orch_mod.CycleOrchestrator._log_obi_ofi_metrics(bot, SimpleNamespace(agg_prices={"A": quote}))
    assert logged == [0.0, -0.5]


def test_hold_days_do_not_depend_on_the_timezone(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Europe/Kyiv")
    time.tzset()
    db = ProfitTrackerDB(str(tmp_path / "trades.db"))
    try:
        db.record_buy("A", 10.0)
        assert db.record_sell("A", 12.0, 0.1)["hold_days"] == pytest.approx(0.0, abs=0.001)
    finally:
        db.close()
        monkeypatch.undo()
        time.tzset()


def _reflect(returns: list[float]):
    trades = [TradeRecord("A", 1.0, 1.0, profit=r) for r in returns]
    return SelfReflectionEngine()._calculate_metrics(trades)


@pytest.mark.parametrize("returns", [[0.05, 0.05, -0.02], [0.05, 0.05, -0.02, -0.02]])
def test_sortino_uses_downside_deviation_over_all_trades(returns: list[float]) -> None:
    mean = sum(returns) / len(returns)
    downside = math.sqrt(sum(min(r, 0.0) ** 2 for r in returns) / len(returns))
    assert _reflect(returns).sortino_ratio == pytest.approx(mean / downside * math.sqrt(252))


def test_hmm_audit_line_has_the_number_of_states(monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    ok = {"pass": True}
    for name in ("obi", "vwap_filter", "cvd_vpin", "adverse_selection", "vol_regime", "roll_spread"):
        monkeypatch.setattr(pipe, f"check_{name}", MagicMock(return_value=ok))
    monkeypatch.setattr(Config, "STRICT_MICROSTRUCTURE_FILTERS", True)
    monkeypatch.setattr("src.analysis.algo_pack.ewma.ema_crossover", lambda *a, **k: "neutral")
    monkeypatch.setattr("src.analysis.algo_pack.ewma.macd_signal", lambda *a, **k: "neutral")
    prices = [10.0 + 0.1 * math.sin(i) for i in range(80)]
    with caplog.at_level(logging.INFO, logger="SnipingBot"):
        pipe.run_microstructure_pipeline(title="A", base_price=10.0, best_ask=10.0, best_bid=9.9,
                                         ask_count=5, bid_count=5, price_history=prices)
    assert "n_states=4" in caplog.text
