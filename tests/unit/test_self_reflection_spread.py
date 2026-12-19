"""Self-reflection must not accumulate its MIN_SPREAD_PCT adjustment from cycle to cycle.

Until 2026-12-19 every cycle added the cached adjustment to the already adjusted value:
1.5% became 63.5% thirty cycles after the first analysis of ten slightly losing trades.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.analytics.self_reflection import ReflectionResult, SelfReflectionEngine, TradeRecord
from src.config import Config
from src.core.target_sniping import core as core_mod

LOSSES = [-0.01, 0.005, -0.02, 0.01, -0.01, 0.005, -0.01, 0.01, -0.015, 0.005]
PROFITS = [0.05, 0.04, 0.06, 0.05, 0.03, 0.05, 0.04, 0.06, 0.02, 0.05]


@pytest.fixture(autouse=True)
def _config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Config, "MIN_SPREAD_PCT", 1.5)
    monkeypatch.setattr(Config, "SELF_REFLECTION_INTERVAL", 100)


def _engine(returns: list[float]) -> SelfReflectionEngine:
    engine = SelfReflectionEngine()
    trades = [
        TradeRecord(hash_name="Item", buy_price=10.0, expected_sell_price=10.0, actual_sell_price=10.0,
                    fee_paid=0.0, profit=10.0 * r, hold_days=7.0, timestamp=0.0)
        for r in returns
    ]
    engine.analyze_recent_trades = AsyncMock(return_value=engine._calculate_metrics(trades))
    return engine


async def _run_cycles(engine: SelfReflectionEngine, first: int, last: int) -> list[float]:
    """The same two calls as in scheduler.py."""
    spreads = []
    for cycle in range(first, last + 1):
        engine.apply_spread_adjustment(await engine.maybe_run_reflection(cycle))
        spreads.append(Config.MIN_SPREAD_PCT)
    return spreads


@pytest.mark.parametrize(("returns", "adjusted"), [(LOSSES, 3.5), (PROFITS, 0.5)])
async def test_adjustment_is_applied_once(returns: list[float], adjusted: float) -> None:
    spreads = await _run_cycles(_engine(returns), 1, 350)  # three analyses
    assert spreads[:99] == [1.5] * 99
    assert spreads[99:] == [adjusted] * 251


async def test_spread_does_not_go_below_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Config, "MIN_SPREAD_PCT", 0.4)
    assert (await _run_cycles(_engine(PROFITS), 1, 120))[-1] == 0.0


async def test_configured_value_returns_when_confidence_is_lost() -> None:
    engine = _engine(LOSSES)
    await _run_cycles(engine, 1, 100)
    assert Config.MIN_SPREAD_PCT == 3.5
    engine.analyze_recent_trades = AsyncMock(return_value=ReflectionResult(confidence=0.0))
    assert (await _run_cycles(engine, 101, 200))[-1] == 1.5


async def test_reloaded_env_value_becomes_the_base() -> None:
    engine = _engine(LOSSES)
    await _run_cycles(engine, 1, 100)
    Config.MIN_SPREAD_PCT = 4.0  # ConfigWatcher applied a new .env
    assert await _run_cycles(engine, 101, 103) == [6.0] * 3


async def test_profit_margin_does_not_add_the_adjustment_again(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _engine(LOSSES)
    await _run_cycles(engine, 1, 100)
    engine.get_volatility_regime_adjustment = AsyncMock(return_value=0.0)
    monkeypatch.setattr(core_mod.event_shield, "get_margin_multiplier", lambda: 1.0)
    loop = SimpleNamespace(self_reflection=engine)
    assert await core_mod.SnipingLoop.get_min_profit_margin(loop) == pytest.approx(0.035)  # type: ignore[arg-type]
