"""Prefetch and evaluate stages of the trading cycle."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.cycle_orchestrator import CycleOrchestrator
from src.utils.fee_utils import get_sell_fee_rate
from tests.fixtures import dmarket_v2 as dm
from tests.unit._cycle_helpers import _make_ctx, _make_orchestrator


class TestStagePrefetch:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_prefetch_pump_detection(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """Prefetch runs pump detection (lines 210-214)."""
        orch = _make_orchestrator()
        orch.pump_detector = MagicMock()

        ctx = _make_ctx()
        ctx.items = []
        ctx.agg_prices = {"AK-47": {"best_ask": 10.0}}


        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.ORACLE_TOP_K_VALIDATE = 10
            mock_config.CVD_ENABLED = False
            mock_config.VWAP_FILTER_ENABLED = False
            mock_config.VPIN_ENABLED = False
            await CycleOrchestrator._stage_prefetch(orch, ctx)

        orch.pump_detector.check_price.assert_called_once_with("AK-47", 10.0)

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_prefetch_sales_cache(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """Prefetch fetches sales cache for CVD/VPIN (lines 217-226)."""
        orch = _make_orchestrator()
        orch.client.get_last_sales = AsyncMock(return_value=[{"price": 10.0}])

        ctx = _make_ctx()
        ctx.items = []
        ctx.agg_prices = {"AK-47": {"best_ask": 10.0}}


        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.ORACLE_TOP_K_VALIDATE = 10
            mock_config.CVD_ENABLED = True
            mock_config.VWAP_FILTER_ENABLED = False
            mock_config.VPIN_ENABLED = False
            mock_config.CVD_WINDOW_ITEMS = 10
            await CycleOrchestrator._stage_prefetch(orch, ctx)

        assert "AK-47" in orch._sales_cache

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_prefetch_loads_the_fee_list(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """The fee list is loaded even without candidates: the sell side needs it too."""
        orch = _make_orchestrator()
        orch.client.get_customized_fees_all = AsyncMock(
            return_value={"defaultFee": {"minAmount": 1, "fraction": "0.07"}, "reducedFees": []}
        )

        ctx = _make_ctx()
        ctx.items = []
        ctx.agg_prices = {}


        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.ORACLE_TOP_K_VALIDATE = 10
            mock_config.CVD_ENABLED = False
            mock_config.VWAP_FILTER_ENABLED = False
            mock_config.VPIN_ENABLED = False
            await CycleOrchestrator._stage_prefetch(orch, ctx)

        assert get_sell_fee_rate("any", 10.0) == 0.07


class TestStageEvaluate:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_evaluate_empty_candidates(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()

        ctx = _make_ctx()
        ctx.items = []
        ctx.agg_prices = {}

        ctx.current_margin = 0.05
        result = await CycleOrchestrator._stage_evaluate(orch, ctx)

        assert result.instant_buys == []

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_evaluate_filters_buy_actions(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        mock_db.get_virtual_inventory.return_value = []

        buy_result = {"buy_offer": {"offerId": "test"}, "title": "AK-47", "base_price": 10.0}
        orch._evaluate_candidate = AsyncMock(return_value=buy_result)

        ctx = _make_ctx()
        ctx.items = [dm.market_offer("i1", "AK-47", price_cents=1000)]
        ctx.agg_prices = {"AK-47": {"best_ask": 10.0}}

        ctx.current_margin = 0.05

        with patch("src.core.target_sniping.ranking.rank_candidates_by_spread", return_value=ctx.items):
            result = await CycleOrchestrator._stage_evaluate(orch, ctx)

        assert len(result.instant_buys) == 1
        assert "buy_offer" in result.instant_buys[0]

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_evaluate_handles_exception_in_candidate(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        mock_db.get_virtual_inventory.return_value = []
        orch._evaluate_candidate = AsyncMock(side_effect=Exception("eval boom"))

        ctx = _make_ctx()
        ctx.items = [dm.market_offer("i1", "AK-47", price_cents=1000)]
        ctx.agg_prices = {"AK-47": {"best_ask": 10.0}}

        ctx.current_margin = 0.05

        with patch("src.core.target_sniping.ranking.rank_candidates_by_spread", return_value=ctx.items):
            result = await CycleOrchestrator._stage_evaluate(orch, ctx)

        assert result.instant_buys == []


class TestPrefetchExtended:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_sales_cache_exception_handled(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """Sales cache fetch exception is caught (lines 225-226)."""
        orch = _make_orchestrator()
        orch.client.get_last_sales = AsyncMock(side_effect=Exception("api error"))

        ctx = _make_ctx()
        ctx.items = []
        ctx.agg_prices = {"AK-47": {"best_ask": 10.0}}


        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.ORACLE_TOP_K_VALIDATE = 10
            mock_config.CVD_ENABLED = True
            mock_config.VWAP_FILTER_ENABLED = False
            mock_config.VPIN_ENABLED = False
            mock_config.CVD_WINDOW_ITEMS = 10
            result = await CycleOrchestrator._stage_prefetch(orch, ctx)

        # Should not raise
        assert result is not None
