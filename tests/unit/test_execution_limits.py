# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""Limits and risk checks before a buy batch is sent."""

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


class TestSlippageEdgeCases:
    """Additional slippage protection tests."""

    @pytest.mark.asyncio
    async def test_slippage_no_matching_item_uses_first_listing(self, _patch_execution):
        """When item_id doesn't match any listing, use first listing price."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        # Listing has different itemId
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("other_id", price_cents=1000)))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item(base_price=10.0)],
            current_balance=100.0, game_id="a8db",
        )

        # Exact offer not found, should block (return None)
        _patch_execution.record_placed_target.assert_not_called()

    @pytest.mark.asyncio
    async def test_slippage_exactly_at_threshold_proceeds(self, _patch_execution):
        """5% slippage exactly should proceed (not > 5%)."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        # base_price=10.0, listing at 1050 cents = $10.50 → 5.0% slippage
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1050)))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item(base_price=10.0)],
            current_balance=100.0, game_id="a8db",
        )

        # 5.0% is NOT > 5.0%, so it proceeds
        _patch_execution.record_placed_target.assert_called_once()


class TestRiskBlockingEdgeCases:
    """Additional risk blocking tests."""

    @pytest.mark.asyncio
    async def test_risk_blocks_one_of_two_items(self, _patch_execution):
        """Only the risk-blocked item is skipped; the other proceeds."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()

        # Return matching listing for each item's slippage check
        async def _slippage_check(game_id, limit, title, **_filters):
            items_map = {
                "Blocked": dm.market_offer("i1", price_cents=5000),
                "Allowed": dm.market_offer("i2", price_cents=500),
            }
            obj = items_map.get(title, dm.market_offer("unknown", price_cents=500))
            return dm.offers_page(obj)

        mixin.client.get_market_items_v2 = AsyncMock(side_effect=_slippage_check)

        def _risk_check(**kwargs):
            result = MagicMock()
            result.adjusted_size_usd = None
            if kwargs.get("item_title") == "Blocked":
                result.allowed = False
                result.reason = "too expensive"
            else:
                result.allowed = True
            return result

        mixin.risk.pre_trade_check = MagicMock(side_effect=_risk_check)

        items = [
            _make_item(title="Blocked", item_id="i1", base_price=50.0),
            _make_item(title="Allowed", item_id="i2", base_price=5.0),
        ]

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=items, current_balance=100.0, game_id="a8db",
        )

        # Only "Allowed" should be recorded
        assert _patch_execution.record_placed_target.call_count == 1
        recorded_title = _patch_execution.record_placed_target.call_args[0][1]
        assert recorded_title == "Allowed"


class TestFrozenFundsLogging:
    """Tests for frozen funds logging (lines 72-78)."""

    @pytest.mark.asyncio
    async def test_frozen_funds_log_message(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        _patch_execution.get_total_equity.return_value = {
            "assets": 50.0, "count": 2, "frozen": 30.0,
            "available": 70.0, "total": 100.0,
        }

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        # Should still proceed — frozen funds just logged
        _patch_execution.record_placed_target.assert_called_once()

    @pytest.mark.asyncio
    async def test_risk_equity_update_failure_continues(self, _patch_execution):
        """If risk._update_equity raises, code falls through with raw balance."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.risk._update_equity = MagicMock(side_effect=Exception("db down"))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        # Should still proceed
        _patch_execution.record_placed_target.assert_called_once()


class TestProdRiskBlock:
    """Tests for pre-trade risk block in PROD path (lines 140-167)."""

    @pytest.mark.asyncio
    async def test_prod_risk_blocks_item(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        risk_result = MagicMock()
        risk_result.allowed = False
        risk_result.reason = "drawdown freeze"
        risk_result.adjusted_size_usd = None
        mixin.risk.pre_trade_check = MagicMock(return_value=risk_result)

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_risk_event.assert_called()
        mixin.client.buy_items.assert_not_called()

    @pytest.mark.asyncio
    async def test_prod_all_blocked_returns_early(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        risk_result = MagicMock()
        risk_result.allowed = False
        risk_result.reason = "halt"
        risk_result.adjusted_size_usd = None
        mixin.risk.pre_trade_check = MagicMock(return_value=risk_result)

        items = [
            _make_item(title="A", item_id="i1", base_price=5.0),
            _make_item(title="B", item_id="i2", base_price=8.0),
        ]

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=items, current_balance=100.0, game_id="a8db",
        )

        mixin.client.buy_items.assert_not_called()


class TestInventoryValueCap:
    """Tests for inventory value cap (lines 190-196) and post-buy checks (331-354)."""

    @pytest.mark.asyncio
    async def test_inventory_value_cap_blocks(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        _patch_execution.get_total_equity.return_value = {
            "assets": 9999.0, "count": 1, "frozen": 0.0,
            "available": 100.0, "total": 10000.0,
        }

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item(base_price=10.0)],
            current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_not_called()


class TestLiquidityRejection:
    """The daily spend limit is checked before the purchase, not after it."""

    @pytest.mark.asyncio
    async def test_liquidity_rejection_skips_item(self, _patch_execution):
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.liquidity.can_spend = MagicMock(return_value=False)

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        mixin.client.buy_items.assert_not_called()
        _patch_execution.record_placed_target.assert_not_called()
        mixin.liquidity.record_spend.assert_not_called()


class TestCachedEquityFallback:
    """Tests for cached equity fallback path (lines 175-178)."""

    @pytest.mark.asyncio
    async def test_no_risk_attribute_skips_equity_update(self, _patch_execution):
        """When mixin has no risk attribute, cached equity stays None."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        # Remove risk entirely so hasattr(self, "risk") is False
        delattr(mixin, "risk")

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_called_once()

    @pytest.mark.asyncio
    async def test_non_dict_equity_fallback(self, _patch_execution):
        """When get_total_equity returns non-dict, use default counts (line 178)."""
        _exec_mod.Config.DRY_RUN = True
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        # Remove risk so cached equity path is skipped entirely
        delattr(mixin, "risk")
        # Make get_total_equity return non-dict
        _patch_execution.get_total_equity = MagicMock(return_value="not_a_dict")

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        _patch_execution.record_placed_target.assert_called_once()


class TestPostBuyWarnings:
    """Tests for post-buy inventory warnings (lines 331-354).

    These warnings are defensive checks that fire when equity/inventory state
    changes between the pre-buy check and the post-buy recording. They use
    fresh DB queries (not cached values).
    """

    @pytest.mark.asyncio
    async def test_post_buy_equity_check_runs(self, _patch_execution):
        """Post-buy equity check executes without error (lines 331-347)."""
        _exec_mod.Config.DRY_RUN = False
        from src.core.target_sniping.execution import _ExecutionMixin

        mixin = _make_mixin()
        mixin.client.get_market_items_v2 = AsyncMock(return_value=dm.offers_page(dm.market_offer("item_001", price_cents=1000)))
        mixin.client.buy_items = AsyncMock(return_value=dm.buy_response(started={"offer_item_001": True}))

        await _ExecutionMixin._execute_instant_buys(
            mixin, instant_buys=[_make_item()], current_balance=100.0, game_id="a8db",
        )

        # Post-buy check ran (get_total_equity called multiple times)
        assert _patch_execution.get_total_equity.call_count >= 2
        _patch_execution.record_placed_target.assert_called_once()
