"""Tests for cycle_orchestrator.py — pipeline stage decomposition."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.target_sniping.cycle_orchestrator import CycleContext, CycleOrchestrator
from tests.unit._cycle_helpers import _make_ctx, _make_orchestrator


class TestCycleContext:

    def test_default_values(self):
        ctx = CycleContext()
        assert ctx.game_id == ""
        assert ctx.current_balance == 0.0
        assert ctx.effective_balance == 0.0
        assert ctx.dynamic_max_price == 0.0
        assert ctx.agg_prices == {}
        assert ctx.items == []
        assert ctx.instant_buys == []
        assert ctx.is_fresh_cycle is False
        assert ctx.total_spent == 0.0
        assert ctx.total_earned == 0.0

    def test_custom_values(self):
        ctx = CycleContext(game_id="a8db", current_balance=50.0, effective_balance=45.0)
        assert ctx.game_id == "a8db"
        assert ctx.current_balance == 50.0
        assert ctx.effective_balance == 45.0

    def test_field_defaults_are_independent(self):
        ctx1 = CycleContext()
        ctx2 = CycleContext()
        ctx1.items.append({"title": "test"})
        assert len(ctx2.items) == 0


class TestStagePrepare:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_prepare_sets_balance(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.client.get_real_balance = AsyncMock(return_value=150.0)

        ctx = _make_ctx(balance=0.0)
        result = await CycleOrchestrator._stage_prepare(orch, ctx)

        assert result.current_balance == 150.0
        assert result.balance_before == 150.0

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_prepare_increments_counter(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.deep_scan_counter = 4
        orch.client.get_real_balance = AsyncMock(return_value=100.0)

        ctx = _make_ctx()
        result = await CycleOrchestrator._stage_prepare(orch, ctx)

        assert orch.deep_scan_counter == 5
        assert result.is_fresh_cycle is True

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_prepare_dynamic_max_price(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.client.get_real_balance = AsyncMock(return_value=200.0)

        ctx = _make_ctx()
        result = await CycleOrchestrator._stage_prepare(orch, ctx)

        assert result.effective_balance > 0
        assert result.dynamic_max_price > 0


class TestStageExecute:

    @pytest.mark.asyncio
    async def test_execute_empty_buys_is_noop(self):
        orch = _make_orchestrator()
        ctx = _make_ctx()
        ctx.instant_buys = []

        result = await CycleOrchestrator._stage_execute(orch, ctx)

        orch._execute_instant_buys.assert_not_called()
        assert result.total_spent == 0.0

    @pytest.mark.asyncio
    async def test_execute_calls_buy_with_all_items(self):
        orch = _make_orchestrator()
        orch.client.get_real_balance = AsyncMock(return_value=100.0)
        orch._execute_instant_buys = AsyncMock(return_value=5.0)

        ctx = _make_ctx()
        ctx.instant_buys = [
            {"title": "Item A", "base_price": 5.0},
            {"title": "Item B", "base_price": 8.0},
        ]

        result = await CycleOrchestrator._stage_execute(orch, ctx)

        orch._execute_instant_buys.assert_called_once()
        call_kwargs = orch._execute_instant_buys.call_args[1]
        assert len(call_kwargs["instant_buys"]) == 2
        assert result.total_spent == 5.0  # Item B was not bought: only paid money is counted

    @pytest.mark.asyncio
    async def test_execute_passes_effective_balance_to_buy(self):
        orch = _make_orchestrator()
        orch.client.get_real_balance = AsyncMock(return_value=20.0)

        ctx = _make_ctx()
        ctx.instant_buys = [{"title": "Item", "base_price": 5.0}]

        await CycleOrchestrator._stage_execute(orch, ctx)

        orch._execute_instant_buys.assert_called_once()
        call_kwargs = orch._execute_instant_buys.call_args[1]
        # effective = 20.0 - BALANCE_RESERVE_USD (5.0) = 15.0
        assert call_kwargs["current_balance"] == 15.0

    @pytest.mark.asyncio
    async def test_execute_continues_on_buy_error(self):
        orch = _make_orchestrator()
        orch.client.get_real_balance = AsyncMock(return_value=100.0)
        orch._execute_instant_buys = AsyncMock(side_effect=Exception("API 500"))

        ctx = _make_ctx()
        ctx.instant_buys = [{"title": "Item", "base_price": 5.0}]

        result = await CycleOrchestrator._stage_execute(orch, ctx)

        assert result.total_spent == 0.0


class TestStagePostprocess:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_postprocess_calls_resale(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch.reprice_counter = 60
        orch.client.get_real_balance = AsyncMock(return_value=100.0)
        orch.risk.get_state.return_value = MagicMock(current_drawdown_pct=0.0)

        ctx = _make_ctx(balance=100.0)
        ctx.balance_before = 100.0
        ctx.total_spent = 5.0

        await CycleOrchestrator._stage_postprocess(orch, ctx)

        orch.auto_resale.assert_called_once()

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_postprocess_calls_reprice(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch.reprice_counter = 60
        orch.client.get_real_balance = AsyncMock(return_value=100.0)
        orch.risk.get_state.return_value = MagicMock(current_drawdown_pct=0.0)

        ctx = _make_ctx(balance=100.0)
        ctx.balance_before = 100.0

        await CycleOrchestrator._stage_postprocess(orch, ctx)

        orch.reprice_unsold_offers.assert_called_once()

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_postprocess_tracks_balance_after(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch.reprice_counter = 1
        orch.client.get_real_balance = AsyncMock(return_value=120.0)
        orch.risk.get_state.return_value = MagicMock(current_drawdown_pct=0.0)

        ctx = _make_ctx(balance=100.0)
        ctx.balance_before = 100.0
        ctx.total_spent = 10.0

        await CycleOrchestrator._stage_postprocess(orch, ctx)

        assert ctx.balance_after == 120.0
        assert ctx.total_earned == 30.0

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_postprocess_equity_uses_cost_basis_like_gates(self, mock_db):
        """End-of-cycle equity = cash + cost basis (get_total_equity), same as the gates.

        Previously it was cash + best_bid of titles present in agg_prices, so an open
        position without a quote counted as 0 and showed up as a drawdown.
        """
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        mock_db.get_total_equity.return_value = {
            "cash": 40.0, "frozen": 0.0, "available": 40.0,
            "assets": 3.0, "total": 43.0, "count": 1,
        }
        mock_db.get_virtual_inventory.return_value = [{"hash_name": "No Quote Item", "buy_price": 3.0}]
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch.reprice_counter = 1
        orch.inventory_mgr = MagicMock()
        orch.client.get_real_balance = AsyncMock(return_value=40.0)
        orch.risk.get_state.return_value = MagicMock(current_drawdown_pct=0.0)

        ctx = _make_ctx(balance=43.0)
        ctx.balance_before = 43.0
        ctx.total_spent = 3.0
        ctx.agg_prices = {}

        await CycleOrchestrator._stage_postprocess(orch, ctx)

        mock_db.get_total_equity.assert_called_with(40.0)
        orch.risk._update_equity.assert_called_once_with(43.0)

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_postprocess_handles_resale_error(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        orch = _make_orchestrator()
        orch.deep_scan_counter = 1
        orch.reprice_counter = 1
        orch.auto_resale = AsyncMock(side_effect=Exception("resale boom"))
        orch.client.get_real_balance = AsyncMock(return_value=100.0)
        orch.risk.get_state.return_value = MagicMock(current_drawdown_pct=0.0)

        ctx = _make_ctx(balance=100.0)
        ctx.balance_before = 100.0

        await CycleOrchestrator._stage_postprocess(orch, ctx)
        orch.auto_resale.assert_awaited_once()


class TestStageOrder:

    @pytest.mark.asyncio
    async def test_stages_execute_in_order(self):
        call_order = []

        class OrderedOrchestrator(CycleOrchestrator):
            async def _stage_prepare(self, ctx):
                call_order.append("prepare")
        
                return ctx

            async def _stage_scan(self, ctx):
                call_order.append("scan")
                ctx.agg_prices = {"test": {}}
                ctx.items = [{"itemId": "1"}]
                return ctx

            async def _stage_prefetch(self, ctx):
                call_order.append("prefetch")
                return ctx

            async def _stage_evaluate(self, ctx):
                call_order.append("evaluate")
                return ctx

            async def _stage_execute(self, ctx):
                call_order.append("execute")
                return ctx

            async def _stage_postprocess(self, ctx):
                call_order.append("postprocess")

        orch = OrderedOrchestrator()
        orch.client = AsyncMock()

        ctx = CycleContext(game_id="a8db")
        ctx = await orch._stage_prepare(ctx)
        ctx = await orch._stage_scan(ctx)
        ctx = await orch._stage_prefetch(ctx)
        ctx = await orch._stage_evaluate(ctx)
        ctx = await orch._stage_execute(ctx)
        await orch._stage_postprocess(ctx)

        assert call_order == ["prepare", "scan", "prefetch", "evaluate", "execute", "postprocess"]


class TestPrepareExtended:

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_health_state_exception_handled(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """health_state.mark_cycle exception is caught (lines 76-77)."""
        orch = _make_orchestrator()
        orch.client.get_real_balance = AsyncMock(return_value=100.0)

        with (
            patch("src.utils.health_server.health_state") as mock_hs,
        ):
            mock_hs.mark_cycle.side_effect = Exception("health error")
            ctx = _make_ctx()
            result = await CycleOrchestrator._stage_prepare(orch, ctx)
        assert result.current_balance == 100.0

    @pytest.mark.asyncio
    @patch("src.core.target_sniping.cycle_orchestrator.price_db")
    async def test_sync_inventory_every_20_cycles(self, mock_db):
        async def _fake_run(func, *a, **kw): return func(*a, **kw)
        mock_db.run_in_thread = AsyncMock(side_effect=_fake_run)
        """_sync_inventory_statuses called every 20 cycles (line 86)."""
        orch = _make_orchestrator()
        orch.deep_scan_counter = 19  # next will be 20
        orch.client.get_real_balance = AsyncMock(return_value=100.0)

        ctx = _make_ctx()
        await CycleOrchestrator._stage_prepare(orch, ctx)

        orch._sync_inventory_statuses.assert_called_once()
