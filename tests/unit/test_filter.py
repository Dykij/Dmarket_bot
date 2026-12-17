"""Tests for filter.py — per-item candidate evaluation with deep mixin mocking."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.filter import _FilterMixin
from tests.fixtures import dmarket_v2 as dm
from tests.unit._filter_helpers import _make_item, _make_mixin, _make_ms_result, _patch_filter


class TestEvaluateCandidateFullFlow:

    @pytest.mark.asyncio
    async def test_successful_intra_spread(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None
        assert result["strategy"] == "intra_spread"

    @pytest.mark.asyncio
    async def test_microstructure_fail_returns_none(self):
        mixin = _make_mixin()
        ms = _make_ms_result(passed=False, reason="OBI fail")
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(ms_result=ms):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_liquidity_filter_blocks(self):
        mixin = _make_mixin()
        mixin.liquidity.can_spend = MagicMock(return_value=False)
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_crashing_item_returns_none(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter() as mock_db:
            mock_db.is_crashing.return_value = True
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_no_spread_no_edge_returns_none(self):
        """No intra-spread, no cross-market, no oracle discount → None."""
        mixin = _make_mixin()
        # bid == ask → no spread, oracle price close to buy → no discount
        agg = {"AK-47 | Redline": {"best_bid": 10.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_overpriced_vs_oracle_returns_none(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 8.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_zero_bid_ask_returns_none(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 0, "best_ask": 0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_thin_order_book_returns_none(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 0, "bid_count": 0}}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_saturation_blocks(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}
        sat = {"AK-47 | Redline": 3}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05, saturation_counts=sat,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_fee_slippage_fail_returns_none(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(fee_result={"pass": False, "reason": "Spread too thin"}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_list_price_too_thin_returns_none(self):
        """list_price < base_price * 1.02 → None."""
        mixin = _make_mixin()
        # Oracle price = buy price → list_price barely above base → too thin
        agg = {"AK-47 | Redline": {"best_bid": 10.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_liquidity_filter_enabled(self):
        """USE_LIQUIDITY_FILTER blocks non-liquid items."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"USE_LIQUIDITY_FILTER": True}) as mock_db:
            mock_db.get_liquidity_metrics.return_value = {"is_liquid": False, "reason": "too few sales", "total_sales": 1}
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_wash_trading_blocks(self):
        """WASH_TRADING_DETECTION blocks wash-traded items."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"WASH_TRADING_DETECTION": True}) as mock_db:
            mock_db.detect_wash_trading.return_value = False
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_lock_aware_cap_blocks(self):
        """LOCK_AWARE_CAP_ENABLED blocks when locked value exceeds liquid fraction."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"LOCK_AWARE_CAP_ENABLED": True, "LOCK_AWARE_LIQUID_FRACTION": 0.5}) as mock_db:
            mock_db.get_virtual_inventory_locked_value.return_value = 90.0
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
                effective_balance=100.0,
            )
        assert result is None


class TestEarlyReturns:

    @pytest.mark.asyncio
    async def test_empty_title_returns_none(self):
        mixin = _make_mixin()
        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=dm.market_offer("i1", "", price_cents=1000),
                game_id="a8db",  agg_prices={}, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_no_item_id_returns_none(self):
        mixin = _make_mixin()
        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=dm.market_offer("", "AK-47", price_cents=1000),
                game_id="a8db",  agg_prices={}, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_zero_price_returns_none(self):
        mixin = _make_mixin()
        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=dm.market_offer("i1", "AK-47", price_cents=0),
                game_id="a8db",  agg_prices={}, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_already_placed_returns_none(self):
        mixin = _make_mixin()
        with _patch_filter() as mock_db:
            mock_db.has_target_been_placed.return_value = True
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices={}, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_locked_item_returns_none(self):
        mixin = _make_mixin()
        mixin._skip_if_locked = AsyncMock(return_value=True)
        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices={}, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_below_min_price_returns_none(self):
        mixin = _make_mixin()
        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(price_cents=1), game_id="a8db", 
                agg_prices={}, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_bait_detection_blocks(self):
        mixin = _make_mixin()
        with _patch_filter():
            # Override bait detection to block
            with patch("src.core.target_sniping.filter.check_bait_detection", return_value={"pass": False}):
                result = await _FilterMixin._evaluate_candidate(
                    mixin, item=_make_item(), game_id="a8db", 
                    agg_prices={}, current_balance=100.0, current_margin=0.05,
                )
        assert result is None

    @pytest.mark.asyncio
    async def test_above_buy_budget_returns_none(self):
        mixin = _make_mixin()
        mixin.buy_budget = 5.0
        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(price_cents=1000), game_id="a8db", 
                agg_prices={}, current_balance=100.0, current_margin=0.05,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_above_dynamic_max_price_returns_none(self):
        mixin = _make_mixin()
        with _patch_filter(cfg={"MAX_SNIPING_PRICE_USD": 5.0}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(price_cents=1000), game_id="a8db", 
                agg_prices={}, current_balance=100.0, current_margin=0.05,
                dynamic_max_price=5.0,
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_risk_blocks(self):
        mixin = _make_mixin()
        risk_result = MagicMock()
        risk_result.allowed = False
        risk_result.reason = "drawdown"
        risk_result.adjusted_size_usd = None
        mixin.risk.pre_trade_check = MagicMock(return_value=risk_result)
        with _patch_filter():
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices={}, current_balance=100.0, current_margin=0.05,
                dynamic_max_price=100.0,
            )
        assert result is None
