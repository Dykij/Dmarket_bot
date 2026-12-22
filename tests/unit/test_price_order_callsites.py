"""Audit 2026-12-13 (E1): get_recent_prices returns NEWEST FIRST; EWMA vol, Kelly and the
microstructure indicators expect OLDEST FIRST. Callers must reverse the history."""

from __future__ import annotations

import math
import time
from unittest.mock import AsyncMock, patch

import pytest

from src.analysis.algo_pack.ewma import ewma_volatility
from src.core.target_sniping.filter import _FilterMixin
from tests.unit._filter_helpers import _make_item, _make_mixin, _patch_filter
from tests.unit.test_position_guard import FakePositionGuard

CHRONO = [10.0, 10.1, 10.0, 10.2, 10.1, 10.3, 10.2, 10.4, 10.3, 10.5, 10.4, 10.6]


def _desc_rows(prices_oldest_first: list[float]) -> list[tuple[float, float]]:
    now = time.time()
    n = len(prices_oldest_first)
    rows = [(p, now - (n - i) * 3600) for i, p in enumerate(prices_oldest_first)]
    rows.reverse()  # newest first, like PriceHistoryDB.get_recent_prices
    return rows


def test_ewma_volatility_reference_value() -> None:
    # returns 0.01, 0.01, 0.05 -> var: 1e-4, 1e-4, 0.06*0.0025 + 0.94*1e-4 = 2.44e-4
    prices = [100.0, 101.0, 102.01, 107.1105]
    assert ewma_volatility(prices, alpha=0.06) == pytest.approx(math.sqrt(2.44e-4), rel=1e-9)


def test_ewma_volatility_weights_recent_shock_more() -> None:
    # long calm prefix so the seed variance (first squared return) has decayed
    calm_then_shock = [100.0] * 60 + [110.0, 99.0, 108.9]
    shock_then_calm = list(reversed(calm_then_shock))
    assert ewma_volatility(calm_then_shock) > ewma_volatility(shock_then_calm)


@pytest.mark.asyncio
async def test_position_guard_passes_oldest_first_to_ewma() -> None:
    guard = FakePositionGuard()
    guard._current_agg_prices = {"AK-47 | Redline": {"best_bid": 10.0, "best_ask": 10.5}}
    item = {
        "id": 1, "hash_name": "AK-47 | Redline", "buy_price": 10.0, "status": "idle",
        "acquired_at": time.time() - 24 * 3600, "dm_item_id": "x", "strategy": "demand",
    }
    seen: list[list[float]] = []

    def _capture(prices: list[float], alpha: float = 0.06) -> float:
        seen.append(list(prices))
        return 0.0

    with patch("src.core.target_sniping.position_guard.price_db") as mock_db, \
         patch("src.core.target_sniping.position_guard.STOP_LOSS_ENABLED", True), \
         patch("src.core.target_sniping.position_guard.STOP_LOSS_MIN_AGE_HOURS", 1.0), \
         patch("src.core.target_sniping.position_guard.Config.DEMAND_STRATEGY_ENABLED", True), \
         patch("src.core.target_sniping.position_guard.ewma_volatility", side_effect=_capture):
        mock_db.get_virtual_inventory.return_value = [item]
        mock_db.get_recent_prices.return_value = _desc_rows(CHRONO)
        guard._execute_liquidation = AsyncMock(return_value=0)
        await guard.check_stop_losses("a8db")

    assert seen == [CHRONO]


@pytest.mark.asyncio
async def test_filter_passes_oldest_first_to_pipeline_and_kelly() -> None:
    mixin = _make_mixin()
    agg = {"AK-47 | Redline": {"best_bid": 15.0, "best_ask": 10.0, "ask_count": 5, "bid_count": 3}}
    kelly_prices: list[list[float]] = []

    def _kelly(*, win_rate: float, win_loss_ratio: float, prices: list[float], base_fraction: float) -> float:
        kelly_prices.append(list(prices))
        return 0.05

    async def _run_in_thread(fn, *args, **kwargs):
        # execute only the history read; every other DB call keeps the fixture's False
        if fn in (mock_db.get_recent_prices, mock_db.get_virtual_inventory):
            return fn(*args, **kwargs)
        return False

    with _patch_filter(cfg={"KELLY_ENABLED": True, "KELLY_FRACTION": 0.5, "KELLY_FLOOR_PCT": 1.0}) as mock_db, \
         patch("src.core.target_sniping.filter.price_db.run_in_thread", side_effect=_run_in_thread), \
         patch("src.analysis.algo_pack.ewma.adaptive_kelly_fraction", side_effect=_kelly), \
         patch("src.core.target_sniping.filter.run_microstructure_pipeline") as pipeline:
        from tests.unit._filter_helpers import _make_ms_result

        pipeline.return_value = _make_ms_result()
        mock_db.get_recent_prices.return_value = _desc_rows(CHRONO)
        mock_db.get_recent_prices.side_effect = None
        mock_db.is_crashing.return_value = False
        await _FilterMixin._evaluate_candidate(
            mixin, item=_make_item(), game_id="a8db",
            # balance large enough that the Kelly cap (5%) does not reject the $10 item before the pipeline
            agg_prices=agg, current_balance=10_000.0, current_margin=0.05,
        )

    assert pipeline.call_args.kwargs["price_history"] == CHRONO
    assert kelly_prices == [CHRONO]
