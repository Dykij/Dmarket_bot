"""Scan stage of the trading cycle."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.core.target_sniping.cycle_orchestrator import CycleOrchestrator
from tests.fixtures import dmarket_v2 as dm
from tests.unit._cycle_helpers import _make_ctx, _make_orchestrator


class TestStageScan:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_scan_with_empty_prices_returns_empty(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.client.get_aggregated_prices = AsyncMock(return_value={})

        ctx = _make_ctx()

        result = await CycleOrchestrator._stage_scan(orch, ctx)

        assert result.agg_prices == {}

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_scan_collects_items(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.client.get_aggregated_prices = AsyncMock(return_value={
            "AK-47 | Redline": {"best_ask": 10.0, "best_bid": 12.0},
        })
        orch._fetch_cheapest_listings = AsyncMock(return_value=[
            dm.market_offer("i1", "AK-47 | Redline", price_cents=1000)
        ])

        async def _fake_secondary(ctx, cursor):
            return ctx.items

        orch._run_secondary_scans = AsyncMock(side_effect=_fake_secondary)

        ctx = _make_ctx()

        result = await CycleOrchestrator._stage_scan(orch, ctx)

        assert len(result.agg_prices) == 1

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_scan_handles_api_error(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.client.get_aggregated_prices = AsyncMock(side_effect=Exception("API down"))

        ctx = _make_ctx()

        result = await CycleOrchestrator._stage_scan(orch, ctx)

        assert result.agg_prices == {}


class TestStageScanExtended:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_capital_velocity_low_skips(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """Capital velocity below minimum skips cycle — but agg_prices still loaded."""
        orch = _make_orchestrator()
        orch.client.get_aggregated_prices = AsyncMock(return_value={"AK-47": {"best_ask": 10.0}})
        mock_db.get_virtual_inventory_weekly_sales.return_value = 1.0
        mock_db.get_virtual_inventory_locked_value.return_value = 0.0
        mock_db.get_state.return_value = "1000.0"  # high avg balance → low velocity

        ctx = _make_ctx()
        ctx.effective_balance = 100.0


        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.CAPITAL_VELOCITY_ENABLED = True
            mock_config.CAPITAL_VELOCITY_MIN = 0.5
            mock_config.DEMAND_STRATEGY_ENABLED = False  # skip OBI/OFI logging
            result = await CycleOrchestrator._stage_scan(orch, ctx)

        # Low velocity → cycle skipped, but agg_prices were loaded before gate
        assert result.agg_prices == {"AK-47": {"best_ask": 10.0}}

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_capital_velocity_exception_handled(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """Capital velocity exception is caught (lines 119-120)."""
        orch = _make_orchestrator()
        orch.client.get_aggregated_prices = AsyncMock(return_value={"AK-47": {"best_ask": 10.0}})
        orch._fetch_cheapest_listings = AsyncMock(return_value=[])
        orch._run_secondary_scans = AsyncMock(return_value=[])
        mock_db.get_virtual_inventory_weekly_sales.side_effect = Exception("db error")

        ctx = _make_ctx()
        ctx.effective_balance = 100.0


        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.CAPITAL_VELOCITY_ENABLED = True
            mock_config.CAPITAL_VELOCITY_MIN = 0.5
            result = await CycleOrchestrator._stage_scan(orch, ctx)

        # Exception caught, continues normally
        assert result.agg_prices == {"AK-47": {"best_ask": 10.0}}

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_scan_collects_items_from_listings(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """Scan populates items from cheapest listings (lines 133-142)."""
        orch = _make_orchestrator()
        orch.client.get_aggregated_prices = AsyncMock(return_value={
            "AK-47": {"best_ask": 10.0, "best_bid": 12.0},
        })
        orch._fetch_cheapest_listings = AsyncMock(return_value=[
            dm.market_offer("i1", "AK-47", price_cents=1000),
        ])
        orch._run_secondary_scans = AsyncMock(side_effect=lambda ctx, cursor: ctx.items)

        ctx = _make_ctx()


        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.CAPITAL_VELOCITY_ENABLED = False
            result = await CycleOrchestrator._stage_scan(orch, ctx)

        assert len(result.items) == 1


class TestRunSecondaryScans:

    @pytest.mark.asyncio
    async def test_float_scan_every_5_cycles(self):
        """Float scan runs every 5 cycles (line 151)."""
        orch = _make_orchestrator()
        orch.deep_scan_counter = 5  # triggers float scan
        orch._fetch_float_filtered_listings = AsyncMock(return_value=[
            {"itemId": "float1", "title": "Doppler"},
        ])

        ctx = _make_ctx()
        ctx.items = [{"itemId": "i1", "title": "AK-47"}]

        result = await CycleOrchestrator._run_secondary_scans(orch, ctx, "")
        assert len(result) == 2  # original + float item

    @pytest.mark.asyncio
    async def test_float_scan_exception_handled(self):
        """Float scan exception is caught (line 158-159)."""
        orch = _make_orchestrator()
        orch.deep_scan_counter = 5
        orch._fetch_float_filtered_listings = AsyncMock(side_effect=Exception("float error"))

        ctx = _make_ctx()
        ctx.items = [{"itemId": "i1", "title": "AK-47"}]

        result = await CycleOrchestrator._run_secondary_scans(orch, ctx, "")
        assert len(result) == 1  # only original

    @pytest.mark.asyncio
    async def test_price_range_scan(self):
        """Price range scan adds items (lines 162-174)."""
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch._fetch_float_filtered_listings = AsyncMock(return_value=[])
        orch._fetch_price_range_listings = AsyncMock(return_value=[
            {"itemId": "pr1", "title": "M4A4"},
        ])

        ctx = _make_ctx()
        ctx.items = [{"itemId": "i1", "title": "AK-47"}]
        ctx.dynamic_max_price = 50.0

        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.PRICE_RANGE_SCAN_ENABLED = True
            mock_config.PRICE_RANGE_CYCLE_INTERVAL = 1
            mock_config.PRICE_RANGE_MIN_USD = 0.5
            mock_config.PRICE_RANGE_MAX_USD = 50.0
            mock_config.LOW_FEE_ITEMS_SCAN_LIMIT = 100
            result = await CycleOrchestrator._run_secondary_scans(orch, ctx, "")

        assert len(result) == 2

    @pytest.mark.asyncio
    async def test_low_fee_scan(self):
        """Low fee scan adds items (lines 177-184)."""
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch._fetch_float_filtered_listings = AsyncMock(return_value=[])
        orch._fetch_low_fee_listings = AsyncMock(return_value=[
            {"itemId": "lf1", "title": "Glock"},
        ])

        ctx = _make_ctx()
        ctx.items = [{"itemId": "i1", "title": "AK-47"}]

        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.PRICE_RANGE_SCAN_ENABLED = False
            mock_config.LOW_FEE_ITEMS_SCAN_LIMIT = 100
            result = await CycleOrchestrator._run_secondary_scans(orch, ctx, "")

        assert len(result) == 2


class TestLowFeeScanExtended:

    @pytest.mark.asyncio
    async def test_low_fee_scan_exception(self):
        """Low-fee scan exception is caught (lines 173-174, 183-184)."""
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch._fetch_float_filtered_listings = AsyncMock(return_value=[])
        orch._fetch_low_fee_listings = AsyncMock(side_effect=Exception("low fee error"))

        ctx = _make_ctx()
        ctx.items = [{"itemId": "i1", "title": "AK-47"}]

        with patch("src.core.target_sniping.cycle_orchestrator.Config") as mock_config:
            mock_config.PRICE_RANGE_SCAN_ENABLED = False
            mock_config.LOW_FEE_ITEMS_SCAN_LIMIT = 100
            result = await CycleOrchestrator._run_secondary_scans(orch, ctx, "")

        assert len(result) == 1  # only original item
