"""Prices of found and held items that are not in Config.TRACKED_TITLES."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.config import Config
from src.core.target_sniping.cycle_orchestrator import CycleOrchestrator
from src.db.price_history.core import PriceHistoryDB
from src.utils import clock
from tests.fixtures import dmarket_v2 as dm
from tests.unit._cycle_helpers import _make_ctx, _make_orchestrator

TRACKED, FOUND, HELD, LISTED = "Tracked", "Found by the low-fee scan", "Held", "Listed"
MODULE = "src.core.target_sniping.cycle_orchestrator"


def _price(ask: float) -> dict[str, float]:
    return {"best_ask": ask, "best_bid": ask - 1, "ask_count": 5, "bid_count": 5}


MARKET = {TRACKED: _price(10.0), FOUND: _price(20.0), HELD: _price(30.0), LISTED: _price(40.0)}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(Config, "TRACKED_TITLES", [TRACKED])
    monkeypatch.setattr(Config, "CAPITAL_VELOCITY_ENABLED", False)
    base = PriceHistoryDB()
    with patch(f"{MODULE}.price_db", base):
        yield base
    base.state_conn.close()
    base.history_conn.close()


def _orchestrator():
    orch = _make_orchestrator()
    orch._price_recorded_at = {}

    async def prices(_game, titles):
        return {t: MARKET[t] for t in titles if t in MARKET}

    orch.client.get_aggregated_prices = AsyncMock(side_effect=prices)

    async def secondary(ctx, _cursor):
        return [*ctx.items, dm.market_offer("o1", FOUND, price_cents=2000)]

    orch._run_secondary_scans = AsyncMock(side_effect=secondary)
    return orch


def _hold(db: PriceHistoryDB) -> None:
    db.add_virtual_item(HELD, 25.0)
    db.add_virtual_item(LISTED, 35.0)
    db.state_conn.execute("UPDATE virtual_inventory SET status = 'listed' WHERE hash_name = ?", (LISTED,))
    db.state_conn.commit()


@pytest.mark.asyncio
async def test_found_and_held_items_get_their_prices(db):
    _hold(db)
    orch = _orchestrator()

    ctx = await CycleOrchestrator._stage_scan(orch, _make_ctx())

    assert ctx.agg_prices == {TRACKED: MARKET[TRACKED], FOUND: MARKET[FOUND]}
    assert orch._current_agg_prices == MARKET  # what listing and the stop-loss read
    asked = [c.kwargs["titles"] for c in orch.client.get_aggregated_prices.await_args_list]
    assert asked == [[TRACKED], [HELD, LISTED], [FOUND]]
    # The bot does not look for more copies of what it holds, the owner's own items included
    assert orch._fetch_cheapest_listings.await_args.args[1] == [TRACKED]


@pytest.mark.asyncio
async def test_found_copy_of_a_held_item_can_be_bought(db):
    db.add_virtual_item(FOUND, 15.0)
    orch = _orchestrator()

    ctx = await CycleOrchestrator._stage_scan(orch, _make_ctx())

    assert ctx.agg_prices == {TRACKED: MARKET[TRACKED], FOUND: MARKET[FOUND]}
    assert orch.client.get_aggregated_prices.await_count == 2


@pytest.mark.asyncio
async def test_no_extra_request_when_every_title_has_a_price(db, monkeypatch):
    monkeypatch.setattr(Config, "TRACKED_TITLES", [TRACKED, FOUND])
    orch = _orchestrator()

    await CycleOrchestrator._stage_scan(orch, _make_ctx())

    assert orch.client.get_aggregated_prices.await_count == 1


@pytest.mark.asyncio
async def test_failed_extra_request_keeps_the_tracked_prices(db, caplog):
    orch = _orchestrator()
    orch.client.get_aggregated_prices = AsyncMock(side_effect=[{TRACKED: MARKET[TRACKED]}, TimeoutError()])

    ctx = await CycleOrchestrator._stage_scan(orch, _make_ctx())

    assert ctx.agg_prices == {TRACKED: MARKET[TRACKED]}
    assert "no prices for 1 more titles" in caplog.text


@pytest.mark.asyncio
async def test_history_is_recorded_for_every_title_once_per_interval(db, monkeypatch):
    monkeypatch.setattr(Config, "PRICE_HISTORY_RECORDING_ENABLED", True)
    monkeypatch.setattr(Config, "PRICE_HISTORY_RECORD_INTERVAL_SEC", 300)
    _hold(db)
    orch = _orchestrator()
    start = 1_700_000_000.0

    for moment in (start, start + 60, start + 300):
        with clock.frozen(moment):
            await CycleOrchestrator._stage_scan(orch, _make_ctx())

    with clock.frozen(start + 300):
        for title, price in MARKET.items():
            assert db.get_recent_prices(title, days=1) == [
                (price["best_ask"], start + 300),
                (price["best_ask"], start),
            ]


@pytest.mark.asyncio
async def test_market_regime_is_measured_on_tracked_titles_only(db):
    orch = _orchestrator()
    ctx = await CycleOrchestrator._stage_scan(orch, _make_ctx())
    assert FOUND in ctx.agg_prices

    with patch("src.core.target_sniping.ranking._update_market_regime", return_value=1.0) as regime:
        await CycleOrchestrator._stage_evaluate(orch, ctx)

    regime.assert_called_once_with({TRACKED: MARKET[TRACKED]})
