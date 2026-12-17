"""Shared helpers of the test_execution family of tests."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping import execution as _exec_mod


def _make_item(
    title: str = "AK-47 | Redline",
    item_id: str = "item_001",
    base_price: float = 10.0,
    list_price: float = 12.0,
    best_bid: float = 11.50,
    best_ask: float = 10.0,
    is_rare: bool = False,
) -> dict[str, Any]:
    return {
        "title": title,
        "item_id": item_id,
        "base_price": base_price,
        "list_price": list_price,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "is_rare": is_rare,
        "buy_offer": {"offerId": f"offer_{item_id}", "price": {"USD": int(base_price * 100)}},
        "strategy": "intra_spread",
    }


def _make_mixin() -> MagicMock:
    mixin = MagicMock()
    mixin.client = AsyncMock()
    mixin.liquidity = MagicMock()
    mixin.risk = MagicMock()
    mixin.risk._current_equity = 100.0
    mixin.risk._peak_equity = 100.0
    # _dynamic_risk must return numeric values for trade_size_result comparisons
    mixin._dynamic_risk = MagicMock()
    mixin._dynamic_risk.evaluate_trade_size.return_value = 10.0
    mixin._failed_offer_ids = {}
    from src.core.target_sniping.execution import _ExecutionMixin
    mixin._prepare_execution_batch = _ExecutionMixin._prepare_execution_batch.__get__(mixin)
    mixin._parse_buy_response = _ExecutionMixin._parse_buy_response.__get__(mixin)
    mixin._check_post_buy_advisory = _ExecutionMixin._check_post_buy_advisory.__get__(mixin)
    mixin._simulate_dry_run_execution = _ExecutionMixin._simulate_dry_run_execution.__get__(mixin)
    mixin._record_execution_outcome = _ExecutionMixin._record_execution_outcome.__get__(mixin)
    mixin._failure_counts = {}
    mixin._simulate_network_latency = AsyncMock()
    mixin._maybe_inject_error = MagicMock()
    mixin._simulate_competition = MagicMock(return_value=True)
    risk_result = MagicMock()
    risk_result.allowed = True
    risk_result.adjusted_size_usd = None
    mixin.risk.pre_trade_check = MagicMock(return_value=risk_result)
    mixin.risk.record_trade_outcome = MagicMock()
    return mixin


async def _fake_run_in_thread(func, *args, **kwargs):
    """Execute the callable passed to run_in_thread so mock methods are invoked."""
    if asyncio.iscoroutinefunction(func):
        return await func(*args, **kwargs)
    return func(*args, **kwargs)


@pytest.fixture(autouse=True)
def _env():
    _exec_mod.Config.DRY_RUN = True  # restored by conftest._reset_config_singleton


@pytest.fixture()
def _mock_notifier():
    n = MagicMock()
    n.buy = AsyncMock()
    return n


@pytest.fixture()
def _patch_execution(_mock_notifier):
    """Patch price_db and notifier at the execution module level."""
    mock_dynamic_risk = MagicMock()
    mock_dynamic_risk.evaluate_trade_size.return_value = MagicMock(
        position_size=10.0, adjusted_price=10.0, kelly_fraction=0.5,
    )
    with (
        patch("src.core.target_sniping.execution.price_db") as mock_db,
        patch("src.core.target_sniping.execution_prepare.price_db", mock_db),
        patch("src.telegram.notifier.notifier", _mock_notifier),
        patch("src.risk.dynamic_manager.DynamicRiskManager", return_value=mock_dynamic_risk),
    ):
        mock_db.get_total_equity.return_value = {
            "assets": 0.0, "count": 0, "frozen": 0.0,
            "available": 100.0, "total": 100.0,
        }
        mock_db.get_virtual_inventory.return_value = []
        mock_db.calculate_vwap.return_value = 10.5
        mock_db.state_conn = MagicMock()
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run_in_thread)
        yield mock_db
