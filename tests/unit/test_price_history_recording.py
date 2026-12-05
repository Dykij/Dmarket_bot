"""Unit tests for BT3: price_history recording behind Config.PRICE_HISTORY_RECORDING_ENABLED."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.config import Config
from src.core.target_sniping.cycle_orchestrator import CycleContext, CycleOrchestrator
from src.db.price_history.core import PriceHistoryDB
from src.utils import clock


class _DummyOrchestrator(CycleOrchestrator):
    def __init__(self, agg_prices: dict):
        self.client = AsyncMock()
        self.client.get_aggregated_prices = AsyncMock(return_value=agg_prices)
        self._current_agg_prices = {}


def test_record_prices_batch_and_get_recent_prices_under_frozen_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    db = PriceHistoryDB()
    try:
        frozen_ts = 1_700_000_000.0
        with clock.frozen(frozen_ts):
            inserted = db.record_prices_batch(
                [
                    ("AK-47 | Redline (Field-Tested)", 12.34, "dmarket"),
                    ("AWP | Asiimov (Field-Tested)", 0.0, "dmarket"),
                    ("M4A4 | Neo-Noir (Field-Tested)", -5.0, "dmarket"),
                    ("Glock-18 | Water Elemental (Minimal Wear)", 4.56, "dmarket"),
                ]
            )
            assert inserted == 2
            redline = db.get_recent_prices("AK-47 | Redline (Field-Tested)", days=1)
            assert redline == [(12.34, frozen_ts)]
            asiimov = db.get_recent_prices("AWP | Asiimov (Field-Tested)", days=1)
            assert asiimov == []
    finally:
        db.state_conn.close()
        db.history_conn.close()


def test_config_defaults():
    assert Config.PRICE_HISTORY_RECORDING_ENABLED is False
    assert Config.PRICE_HISTORY_RECORD_INTERVAL_SEC == 300


@pytest.mark.asyncio
async def test_disabled_flag_does_not_call_record_prices_batch(monkeypatch):
    monkeypatch.setattr(Config, "PRICE_HISTORY_RECORDING_ENABLED", False)
    orch = _DummyOrchestrator({"AK-47 | Redline (Field-Tested)": {"best_ask": 10.5}})
    ctx = CycleContext(game_id="a8db")

    mock_db = MagicMock()
    mock_db.run_in_thread = AsyncMock()
    mock_db.record_prices_batch = MagicMock()

    with patch("src.core.target_sniping.cycle_orchestrator.price_db", mock_db):
        result = await orch._fetch_and_set_aggregated_prices(ctx)

    assert result is True
    mock_db.run_in_thread.assert_not_awaited()
    mock_db.record_prices_batch.assert_not_called()


@pytest.mark.asyncio
async def test_enabled_flag_records_best_ask_and_throttles(monkeypatch):
    monkeypatch.setattr(Config, "PRICE_HISTORY_RECORDING_ENABLED", True)
    monkeypatch.setattr(Config, "PRICE_HISTORY_RECORD_INTERVAL_SEC", 300)

    agg_prices = {
        "AK-47 | Redline (Field-Tested)": {"best_ask": 11.25, "best_bid": 10.0},
        "Zero Ask": {"best_ask": 0.0, "best_bid": 1.0},
        "Negative Ask": {"best_ask": -1.0, "best_bid": 1.0},
        "None Ask": {"best_ask": None, "best_bid": 1.0},
        "Glock-18 | Fade (Factory New)": {"best_ask": 999.0, "best_bid": 950.0},
    }
    orch = _DummyOrchestrator(agg_prices)

    mock_db = MagicMock()
    mock_db.record_prices_batch = MagicMock(return_value=2)
    mock_db.run_in_thread = AsyncMock(side_effect=lambda fn, *args: fn(*args))

    base_ts = 1_700_000_000.0
    with patch("src.core.target_sniping.cycle_orchestrator.price_db", mock_db):
        with clock.frozen(base_ts):
            assert await orch._fetch_and_set_aggregated_prices(CycleContext(game_id="a8db")) is True
        assert mock_db.run_in_thread.await_count == 1
        mock_db.record_prices_batch.assert_called_once_with(
            [
                ("AK-47 | Redline (Field-Tested)", 11.25, "dmarket"),
                ("Glock-18 | Fade (Factory New)", 999.0, "dmarket"),
            ]
        )

        # Within interval (T + 299) -> throttled
        with clock.frozen(base_ts + 299.0):
            assert await orch._fetch_and_set_aggregated_prices(CycleContext(game_id="a8db")) is True
        assert mock_db.run_in_thread.await_count == 1

        # At interval boundary (T + 300) -> records again
        with clock.frozen(base_ts + 300.0):
            assert await orch._fetch_and_set_aggregated_prices(CycleContext(game_id="a8db")) is True
        assert mock_db.run_in_thread.await_count == 2


@pytest.mark.asyncio
async def test_db_exception_does_not_break_fetch_and_set_aggregated_prices(monkeypatch):
    monkeypatch.setattr(Config, "PRICE_HISTORY_RECORDING_ENABLED", True)
    monkeypatch.setattr(Config, "PRICE_HISTORY_RECORD_INTERVAL_SEC", 300)

    orch = _DummyOrchestrator({"AK-47 | Redline (Field-Tested)": {"best_ask": 12.0}})
    mock_db = MagicMock()
    mock_db.record_prices_batch = MagicMock(side_effect=RuntimeError("db locked"))
    mock_db.run_in_thread = AsyncMock(side_effect=RuntimeError("db locked"))

    with patch("src.core.target_sniping.cycle_orchestrator.price_db", mock_db):
        with clock.frozen(1_700_000_000.0):
            res = await orch._fetch_and_set_aggregated_prices(CycleContext(game_id="a8db"))

    assert res is True
    assert orch._current_agg_prices == {"AK-47 | Redline (Field-Tested)": {"best_ask": 12.0}}
