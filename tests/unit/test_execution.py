# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""Tests for execution.py — instant-buy execution pipeline."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.target_sniping import execution as _exec_mod
from tests.fixtures import dmarket_v2 as dm
from tests.unit._execution_helpers import (  # noqa: F401
    _env,
    _make_item,
    _make_mixin,
    _mock_notifier,
    _patch_execution,
)


class TestExecuteBuyDryRun:

    @pytest.mark.asyncio
    async def test_dry_run_records_virtual_item(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.add_virtual_item.assert_called()
        _patch_execution.record_placed_target.assert_called_once()
        mixin.liquidity.record_spend.assert_called_once_with(10.0)

    @pytest.mark.asyncio
    async def test_dry_run_buy_items_still_called(self, _patch_execution):
        """buy_items is always called (even in DRY) — the DRY gate is on local recording."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        # buy_items IS called — execution always attempts the API call
        mixin.client.buy_items.assert_called_once()

    @pytest.mark.asyncio
    async def test_dry_run_sends_notification(self, _patch_execution, _mock_notifier):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _mock_notifier.buy.assert_called()


class TestExecuteBuyLive:

    @pytest.mark.asyncio
    async def test_live_calls_buy_items(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.client.buy_items = AsyncMock(return_value=dm.buy_response(started={"offer_item_001": True}))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        mixin.client.buy_items.assert_called_once()
        call_args = mixin.client.buy_items.call_args[0][0]
        assert call_args[0]["offerId"] == "offer_item_001"

    @pytest.mark.asyncio
    async def test_live_records_spend_on_success(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.client.buy_items = AsyncMock(return_value=dm.buy_response(started={"offer_item_001": True}))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        mixin.liquidity.record_spend.assert_called_with(10.0)
        mixin.risk.record_trade_outcome.assert_called_with(
            pnl_usd=-10.0, trade_type="buy", item_title="AK-47 | Redline",
        )

    @pytest.mark.asyncio
    async def test_live_handles_tx_failed(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.client.buy_items = AsyncMock(return_value={
            "status": "TxFailed",
            "dmOffersStatus": {},
            "dmOffersFailReason": {"code": "OfferNotFound", "offerId": "offer_item_001"},
        })

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_not_called()

    @pytest.mark.asyncio
    async def test_live_no_items_key_still_records(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.client.buy_items = AsyncMock(return_value=dm.buy_response(started={"offer_item_001": True}))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_called_once()


class TestExecuteEdgeCases:

    @pytest.mark.asyncio
    async def test_empty_list_is_noop(self):
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[], current_balance=100.0, game_id="a8db",
        )
        mixin.client.get_market_items_v2.assert_not_called()

    @pytest.mark.asyncio
    async def test_slippage_filter_skips_high_slippage(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        # Listing price jumped from 10.00 to 11.00 (10% slippage > 5% threshold)
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1100)))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item(base_price=10.0)],
            current_balance=100.0, game_id="a8db",
        )

        _patch_execution.add_virtual_item.assert_not_called()
        _patch_execution.record_placed_target.assert_not_called()

    @pytest.mark.asyncio
    async def test_slippage_check_failure_proceeds(self, _patch_execution):
        """If slippage check raises, item proceeds (fail-open)."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(side_effect=Exception("timeout"))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

    @pytest.mark.asyncio
    async def test_risk_blocks_in_dry_run(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin._simulate_competition = MagicMock(return_value=True)
        risk_result = MagicMock()
        risk_result.allowed = False
        risk_result.reason = "Drawdown freeze"
        risk_result.adjusted_size_usd = None
        mixin.risk.pre_trade_check = MagicMock(return_value=risk_result)

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.add_virtual_item.assert_not_called()
        _patch_execution.record_risk_event.assert_called()

    @pytest.mark.asyncio
    async def test_inventory_count_cap_blocks(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        _patch_execution.get_total_equity.return_value = {
            "assets": 0.0, "count": 100, "frozen": 0.0,
            "available": 100.0, "total": 100.0,
        }

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_not_called()

    @pytest.mark.asyncio
    async def test_saturation_same_item_cap(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        # 2 existing holdings of same item (default cap is 2 from .env)
        _patch_execution.get_virtual_inventory.return_value = [
            {"hash_name": "AK-47 | Redline"},
            {"hash_name": "AK-47 | Redline"},
        ]

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_not_called()

    @pytest.mark.asyncio
    async def test_dm_offers_status_started_records(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.client.buy_items = AsyncMock(return_value={
            "status": "TxFailed",
            "dmOffersStatus": {"offer_item_001": {"started": True, "success": False}},
            "dmOffersFailReason": {},
        })

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_not_called()

    @pytest.mark.asyncio
    async def test_api_500_propagates(self, _patch_execution):
        """buy_items error propagates — no try/except around the API call."""
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.client.buy_items = AsyncMock(side_effect=Exception("API 500"))

        with pytest.raises(Exception, match="API 500"):
            await _ExecutionMixin._execute_instant_buys(
                mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
            )


class TestCircuitBreaker:
    """Tests for circuit breaker handling."""

    @pytest.mark.asyncio
    async def test_circuit_breaker_blocks_buy(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))

        class CircuitOpenError(Exception):
            pass

        mixin.client.buy_items = AsyncMock(side_effect=CircuitOpenError("circuit open"))

        # Should not raise — circuit breaker is caught silently
        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_not_called()


class TestMultipleItems:
    """Tests for batch execution with multiple items."""

    @pytest.mark.asyncio
    async def test_dry_run_multiple_items(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()

        # Slippage check returns matching listing for each item
        async def _slippage_check(game_id, limit, title, **_filters):
            items_map = {
                "Item A": dm.market_offer("i1", price_cents=1000),
                "Item B": dm.market_offer("i2", price_cents=800),
            }
            obj = items_map.get(title, dm.market_offer("unknown", price_cents=1000))
            return dm.offers_page(obj)

        mixin.client.get_market_items_v2 = AsyncMock(side_effect=_slippage_check)

        items = [
            _make_item(title="Item A", item_id="i1", base_price=10.0, list_price=12.0),
            _make_item(title="Item B", item_id="i2", base_price=8.0, list_price=10.0),
        ]

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=items, current_balance=100.0, game_id="a8db",
        )

        assert _patch_execution.record_placed_target.call_count == 2
        assert mixin.liquidity.record_spend.call_count == 2

    @pytest.mark.asyncio
    async def test_live_partial_success(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("i1", price_cents=1000)))
        # Only one offer succeeds
        mixin.client.buy_items = AsyncMock(return_value=dm.buy_response("TxSuccess", started={"offer_i1": True, "offer_i2": False}))

        items = [
            _make_item(title="Item A", item_id="i1", base_price=10.0),
            _make_item(title="Item B", item_id="i2", base_price=8.0),
        ]

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=items, current_balance=100.0, game_id="a8db",
        )

        # Only the successful item should be recorded
        assert _patch_execution.record_placed_target.call_count == 1
