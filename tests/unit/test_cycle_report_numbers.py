# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""2026-12-22: numbers the bot reports about a cycle (no trading decision depends on them)."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.target_sniping.execution import _ExecutionMixin
from src.risk.risk_manager import RiskManager
from tests.fixtures import dmarket_v2 as dm
from tests.unit._execution_helpers import _env, _make_item, _make_mixin, _mock_notifier, _patch_execution  # noqa: F401


@pytest.mark.asyncio
async def test_only_bought_items_are_spent_money(_patch_execution) -> None:
    mixin = _make_mixin()
    mixin.client.buy_items.return_value = {"status": "TxSuccess"}
    mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(
        dm.market_offer("a", "A", price_cents=700), dm.market_offer("b", "B", price_cents=300),
    ))
    # The first item is taken by another bot, the second one is bought
    mixin._simulate_competition = MagicMock(side_effect=[False, True])
    spent = await _ExecutionMixin._execute_instant_buys(
        mixin,
        instant_buys=[
            _make_item(title="A", item_id="a", base_price=7.0),
            _make_item(title="B", item_id="b", base_price=3.0),
        ],
        current_balance=100.0,
    )
    assert spent == pytest.approx(3.0)


@pytest.mark.asyncio
async def test_empty_batch_spends_nothing() -> None:
    assert await _ExecutionMixin._execute_instant_buys(
        _make_mixin(), instant_buys=[], current_balance=100.0
    ) == 0.0


def test_liquidity_cost_line_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # The line read risk._last_best_ask, which nobody set, so it was never printed.
    risk = RiskManager(daily_loss_limit_usd=100.0, daily_trade_limit=10, max_drawdown_pct=15.0)
    with caplog.at_level(logging.INFO):
        check = risk.pre_trade_check(10.0, 1000.0, item_title="A", best_bid=8.0, best_ask=10.0)
    assert check.allowed
    # spread 20%, cost 0.5 * 0.2 * 10 = 1.0, VaR 1.0, LVaR 2.0
    line = next(r.getMessage() for r in caplog.records if "LVaR AUDIT" in r.getMessage())
    assert "liquidity_cost=$1.0000" in line and "LVaR=$2.00 (20.0%)" in line
