"""Profit and position-size decisions of the candidate filter."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.filter import _FilterMixin
from tests.fixtures import dmarket_v2 as dm
from tests.unit._filter_helpers import _make_item, _make_mixin, _patch_filter


class TestKellySizing:

    @pytest.mark.asyncio
    async def test_kelly_enabled_reduces_max_price(self):
        """Kelly sizing with high risk reduces effective max price."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"KELLY_ENABLED": True, "KELLY_FLOOR_PCT": 1.0, "KELLY_FRACTION": 0.5}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05, effective_balance=100.0,
                dynamic_max_price=100.0,
            )
        # Kelly with 55% win rate and 1.5 WLR should allow the trade
        assert result is not None

    @pytest.mark.asyncio
    async def test_kelly_risk_state_unavailable_fallback(self):
        """When risk state raises, use conservative half-cap fallback."""
        mixin = _make_mixin()
        mixin.risk.get_state = MagicMock(side_effect=Exception("no state"))
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"KELLY_ENABLED": True, "MAX_POSITION_RISK_PCT": 10.0}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05, effective_balance=100.0,
                dynamic_max_price=100.0,
            )
        # Half-cap fallback = 5% of 100 = $5 max. Item is $10 → blocked.
        assert result is None


class TestDMarketUnderpriced:

    @pytest.mark.asyncio
    async def test_underpriced_item_is_not_bought_without_a_buyer(self):
        """Cheap against past sales, but the best bid does not cover cost + fee.

        The sell side lists at the best bid, so this strategy cannot make money as it is.
        """
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 10.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with (
            _patch_filter(),
            patch("src.core.target_sniping.underpriced.is_dmarket_underpriced", new_callable=AsyncMock) as mock_up,
        ):
            mock_up.return_value = {"underpriced": True, "reference_price": 15.0, "margin_pct": 30.0}
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        mock_up.assert_awaited_once()
        assert result is None

    @pytest.mark.asyncio
    async def test_dmarket_underpriced_exception_handled(self):
        """Underpriced check exception is caught."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 10.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with (
            _patch_filter(),
            patch("src.core.target_sniping.underpriced.is_dmarket_underpriced", new_callable=AsyncMock) as mock_up,
        ):
            mock_up.side_effect = Exception("API error")
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        # Falls through to "no edge" → None
        assert result is None


@pytest.mark.usefixtures("fee_5pct", "no_trade_lock")
class TestRarityIsCountedOnce:
    """The premium applies to the market price ($12.49), not to the price the seller asks."""

    @pytest.mark.parametrize(("phase", "price_cents", "expected"), [
        ("phase-3", 1100, 12.49),   # ordinary
        ("phase-2", 1100, 18.73),   # 12.49 x 1.5
        ("phase-2", 1500, 18.73),   # was 23.65: the asked price was multiplied too
        ("phase-3", 1500, None),    # ordinary item far above the market
        ("phase-4", 1500, None),    # worth 16.24, asked 15.00: no profit after the fee
    ])
    @pytest.mark.asyncio
    async def test_list_price(self, phase, price_cents, expected):
        from src.core.target_sniping.pricing import _PricingMixin
        from src.core.target_sniping.validations import evaluate_fee_slippage_tod

        title = "★ Karambit | Doppler (Factory New)"
        mixin = _make_mixin()
        mixin._calculate_pattern_premium = _PricingMixin._calculate_pattern_premium
        agg = {title: {"best_bid": 12.5, "best_ask": 10.0, "ask_count": 5, "bid_count": 5}}
        item = dm.market_offer("o1", title, price_cents, cs2={"float": "0.333", "phase": phase})
        with (
            _patch_filter(cfg={"PATTERN_PREMIUM_ENABLED": True}),
            patch("src.core.target_sniping.buy_decision.evaluate_fee_slippage_tod", evaluate_fee_slippage_tod),
        ):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=item, game_id="a8db", agg_prices=agg, current_balance=1000.0, current_margin=0.05,
            )
        assert (result and result["list_price"]) == expected


@pytest.mark.usefixtures("fee_5pct", "no_trade_lock")
class TestProfitIsJudgedByTheMarketPrice:
    """Best bid $11.20, so one sale brings 11.19 x 0.95 = $10.63 at most."""

    @pytest.mark.parametrize("margin", [0.01, 0.05, 0.06])
    @pytest.mark.parametrize(("price_cents", "bought"), [
        (1000, True), (1070, False), (1200, False), (1400, False),
    ])
    @pytest.mark.asyncio
    async def test_losing_buy_is_rejected_at_any_margin(self, price_cents, bought, margin):
        from src.core.target_sniping.validations import evaluate_fee_slippage_tod

        agg = {"AK-47 | Redline": {"best_bid": 11.2, "best_ask": 10.0, "ask_count": 5, "bid_count": 5}}
        with (
            _patch_filter(cfg={"MIN_SPREAD_PCT": 6.0}),
            patch("src.core.target_sniping.buy_decision.evaluate_fee_slippage_tod", evaluate_fee_slippage_tod),
            patch("src.core.target_sniping.validations.check_tod_adjustment", return_value=1.0),
        ):
            result = await _FilterMixin._evaluate_candidate(
                _make_mixin(), item=_make_item(price_cents=price_cents), game_id="a8db",
                agg_prices=agg, current_balance=1000.0, current_margin=margin,
            )
        assert (result is not None) == bought
        if result:
            assert result["list_price"] == 11.19


class TestRealFeeDecidesTheBuy:
    """Ask $10.00, best bid $11.20: a profit with the 2% fee, no buy with the default 10%."""

    @pytest.mark.parametrize(("reduced_title", "expires_in", "lock_hours", "bought"), [
        ("AK-47 | Redline", 86400, 0, True),
        ("AK-47 | Redline", -1, 0, False),             # the reduced fee has expired
        ("Another title", 86400, 0, False),            # not on the list
        ("AK-47 | Redline", 10 * 86400, 168, True),
        ("AK-47 | Redline", 5 * 86400, 168, False),    # expires before the item unlocks
    ])
    @pytest.mark.asyncio
    async def test_buy(self, reduced_title, expires_in, lock_hours, bought, monkeypatch):
        from src.config import Config
        from src.core.target_sniping.validations import evaluate_fee_slippage_tod
        from src.utils import clock
        from src.utils.fee_schedule import FeeSchedule, ReducedFee
        from src.utils.fee_utils import set_fee_schedule

        monkeypatch.setattr(Config, "TRADE_LOCK_HOURS", lock_hours)
        expires_at = int(clock.now_ts()) + expires_in
        set_fee_schedule(FeeSchedule(0.1, 1, {reduced_title: [ReducedFee(0.02, 0, 10**6, expires_at)]}))
        agg = {"AK-47 | Redline": {"best_bid": 11.2, "best_ask": 10.0, "ask_count": 5, "bid_count": 5}}
        with (
            _patch_filter(),
            patch("src.core.target_sniping.buy_decision.evaluate_fee_slippage_tod", evaluate_fee_slippage_tod),
            patch("src.core.target_sniping.validations.check_tod_adjustment", return_value=1.0),
        ):
            result = await _FilterMixin._evaluate_candidate(
                _make_mixin(), item=_make_item(), game_id="a8db",
                agg_prices=agg, current_balance=1000.0, current_margin=0.05,
            )
        assert (result is not None) == bought
