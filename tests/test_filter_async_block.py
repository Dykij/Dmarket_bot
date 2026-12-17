"""Медленное чтение истории цен в _evaluate_candidate не останавливает event loop."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import src.core.target_sniping.filter as filter_mod


class DummySniper(filter_mod._FilterMixin):
    _cur_cycle = 1

    async def _extract_and_validate_base_data(self, item):
        return "Test Item", "123", 500, 5.0

    def _passes_hard_filters(self, **kwargs):
        return True

    async def _calculate_position_sizing(self, **kwargs):
        return True


@pytest.mark.asyncio
async def test_evaluate_candidate_does_not_block_event_loop(monkeypatch):
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    def slow_get_recent_prices(*args, **kwargs):
        time.sleep(0.5)
        return []

    monkeypatch.setattr(
        filter_mod,
        "run_microstructure_pipeline",
        lambda **kwargs: SimpleNamespace(passed=False, reason="stop here"),
    )
    with patch.object(filter_mod, "price_db") as mock_price_db:
        mock_price_db.get_recent_prices.side_effect = slow_get_recent_prices
        mock_price_db.run_in_thread.side_effect = asyncio.to_thread
        bg = asyncio.create_task(ticker())
        try:
            result = await DummySniper()._evaluate_candidate(
                item={},
                game_id="a8db",
                agg_prices={
                    "Test Item": {"best_ask": 10.0, "best_bid": 9.0, "ask_count": 50, "bid_count": 50}
                },
                current_balance=1000.0,
                current_margin=0.1,
            )
        finally:
            bg.cancel()

    assert result is None
    mock_price_db.get_recent_prices.assert_called_once()
    assert ticks >= 20
