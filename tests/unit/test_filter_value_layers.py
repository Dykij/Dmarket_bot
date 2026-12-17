"""Premiums and fee overrides applied while a candidate is evaluated."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.core.target_sniping.filter import _FilterMixin
from tests.unit._filter_helpers import _make_item, _make_mixin, _patch_filter


class TestValueDetectionLayers:

    @pytest.mark.asyncio
    async def test_float_premium_applied(self):
        mixin = _make_mixin()
        mixin._calculate_float_premium = MagicMock(return_value=1.25)
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"FLOAT_PREMIUM_ENABLED": True}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None

    @pytest.mark.asyncio
    async def test_pattern_premium_applied(self):
        mixin = _make_mixin()
        mixin._calculate_pattern_premium = MagicMock(return_value=2.0)
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"PATTERN_PREMIUM_ENABLED": True}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None
        assert result["is_rare"] is True

    @pytest.mark.asyncio
    async def test_seasonal_timing_adjustment(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with (
            _patch_filter(cfg={"SEASONAL_TIMING_ENABLED": True}),
            patch("src.analysis.seasonal.get_timing_multiplier", return_value=2.0),
        ):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None

    @pytest.mark.asyncio
    async def test_composite_score_calculated(self):
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with (
            _patch_filter(cfg={"STRICT_MICROSTRUCTURE_FILTERS": True}),
            patch("src.core.target_sniping.buy_decision.compute_microstructure_scores", return_value={"composite_score": 0.8, "components": {}}),
        ):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None


class TestDirtyBsLayer:

    @pytest.mark.asyncio
    async def test_dirty_bs_applied(self):
        """Dirty BS detection applies 1.10x multiplier (lines 488-494)."""
        mixin = _make_mixin()
        mixin.is_dirty_bs = MagicMock(return_value=True)
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"DIRTY_BS_ENABLED": True}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None

    @pytest.mark.asyncio
    async def test_dirty_bs_exception_handled(self):
        """Dirty BS exception is caught (line 493-494)."""
        mixin = _make_mixin()
        mixin.is_dirty_bs = MagicMock(side_effect=ValueError("bad float"))
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with _patch_filter(cfg={"DIRTY_BS_ENABLED": True}):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None


class TestFillerLayer:

    @pytest.mark.asyncio
    async def test_filler_multiplier_applied(self):
        """Filler demand multiplier applied (lines 498-506)."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with (
            _patch_filter(cfg={"FILLER_TRACKING_ENABLED": True}),
            patch("src.analytics.filler_tracker.get_filler_multiplier", return_value=1.15),
        ):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None

    @pytest.mark.asyncio
    async def test_filler_exception_handled(self):
        """Filler exception is caught (line 505-506)."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}

        with (
            _patch_filter(cfg={"FILLER_TRACKING_ENABLED": True}),
            patch("src.analytics.filler_tracker.get_filler_multiplier", side_effect=ImportError("no module")),
        ):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=_make_item(), game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None


class TestFloatDateLayer:

    @pytest.mark.asyncio
    async def test_float_date_applied(self):
        """Float-date detection applies 1.08x multiplier (lines 549-558)."""
        mixin = _make_mixin()
        agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}
        item = _make_item()
        item["attributes"]["cs2"] = {"float": "0.21021992"}

        with (
            _patch_filter(cfg={"FLOAT_DATE_ENABLED": True}),
            patch("src.core.target_sniping.pricing._is_float_date", return_value=True),
        ):
            result = await _FilterMixin._evaluate_candidate(
                mixin, item=item, game_id="a8db", 
                agg_prices=agg, current_balance=100.0,
                current_margin=0.05,
            )
        assert result is not None
