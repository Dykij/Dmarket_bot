"""Shared helpers of the test_cycle_orchestrator family of tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from src.core.target_sniping.cycle_orchestrator import CycleContext


def _make_ctx(game_id: str = "a8db", balance: float = 100.0) -> CycleContext:
    return CycleContext(game_id=game_id, current_balance=balance)


def _make_orchestrator() -> MagicMock:
    orch = MagicMock()
    orch.client = AsyncMock()
    orch.client.get_ordinary_bid = AsyncMock(return_value=None)
    orch.deep_scan_counter = 0
    orch.reprice_counter = 0
    orch.empty_page_count = 0
    orch.pump_detector = None
    orch.risk = MagicMock()
    orch.self_reflection = MagicMock()
    orch._sales_cache = {}
    orch.resale_cycle_limit = 1
    orch._sync_inventory_statuses = AsyncMock()
    orch._fetch_cheapest_listings = AsyncMock(return_value=[])
    orch._fetch_float_phase_listings = AsyncMock(return_value=[])
    orch._fetch_price_range_listings = AsyncMock(return_value=[])
    orch._fetch_low_fee_listings = AsyncMock(return_value=[])
    orch.get_min_profit_margin = AsyncMock(return_value=0.05)
    orch._evaluate_candidate = AsyncMock()
    orch._execute_buy = AsyncMock()
    orch._execute_instant_buys = AsyncMock()
    orch.auto_resale = AsyncMock()
    orch.reprice_unsold_offers = AsyncMock()
    return orch
