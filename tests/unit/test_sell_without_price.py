"""/sell lists only at an ordinary buy order: real SQLite and price correction, stubbed client."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core import resale_pipeline
from src.core.target_sniping import resale_prod
from src.core.target_sniping.crossed_bids import correct_crossed_bids
from src.core.target_sniping.resale_prod import _ResaleProdMixin
from src.db.price_history.core import PriceHistoryDB
from src.telegram.control_bot.commands import views

TITLE = "AK-47 | Redline (Field-Tested)"
NO_BID, NO_ANSWER = "нет обычной заявки на покупку", "цены от DMarket не получены"


@pytest.fixture
def db(tmp_path, monkeypatch):
    inst = PriceHistoryDB(state_db=str(tmp_path / "state.db"), history_db=str(tmp_path / "history.db"))
    monkeypatch.setattr(resale_pipeline, "price_db", inst)
    inst.add_virtual_item(TITLE, 10.0, 0)
    inst.attach_dm_item_id(1, "a1")
    yield inst
    inst.close()


async def _sell(monkeypatch, prices, ordinary: float | None = None) -> tuple[str, MagicMock]:
    client = MagicMock(
        get_aggregated_prices=AsyncMock(side_effect=[prices]),
        get_ordinary_bid=AsyncMock(return_value=ordinary),
        batch_create_offers_v2=AsyncMock(return_value={"offers": [{"id": "o1", "assetId": "a1"}]}),
    )

    @asynccontextmanager
    async def connect():
        yield client

    monkeypatch.setattr(views, "dmarket_client", connect)
    monkeypatch.setattr(views, "sell_blocked_text", lambda: None)
    return await views.sell_top(), client


def _row(db) -> tuple[str, float | None]:
    row = db.state_conn.execute("SELECT status, sell_price FROM virtual_inventory").fetchone()
    return row["status"], row["sell_price"]


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize(("prices", "ordinary", "reason"), [
    ({TITLE: {"best_bid": 0.0, "best_ask": 20.0}}, None, NO_BID),
    ({}, None, NO_ANSWER),
    (TimeoutError("down"), None, NO_ANSWER),
    ({TITLE: {"best_bid": 25.0, "best_ask": 20.0}}, 0.0, NO_BID),
])
async def test_item_without_an_ordinary_bid_is_not_listed(
    db, monkeypatch, caplog, dry_run, prices, ordinary, reason
) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", dry_run)
    with caplog.at_level(logging.WARNING, logger="ResalePipeline"):
        text, client = await _sell(monkeypatch, prices, ordinary)
    client.batch_create_offers_v2.assert_not_called()
    assert _row(db)[0] == "idle"
    assert reason in text and TITLE in text and "No idle items" not in text
    assert any(reason in r.getMessage() and TITLE in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("dry_run", [False, True])
async def test_item_with_an_ordinary_bid_is_listed_at_it(db, monkeypatch, dry_run) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", dry_run)
    text, client = await _sell(monkeypatch, {TITLE: {"best_bid": 15.0, "best_ask": 20.0}})
    if not dry_run:
        assert client.batch_create_offers_v2.call_args.args[0] == [{"asset_id": "a1", "price_usd": 15.0}]
    assert _row(db) == ("listed", 15.0)
    assert "выставлено предметов: 1" in text and "Не выставлены" not in text


async def test_answer_names_the_skipped_item_next_to_the_listed_one(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    db.add_virtual_item("No Bid", 5.0, 0)
    db.attach_dm_item_id(2, "a2")
    text, _ = await _sell(monkeypatch, {TITLE: {"best_bid": 15.0}, "No Bid": {"best_bid": 0.0, "best_ask": 9.0}})
    assert "выставлено предметов: 1" in text
    assert "`No Bid`" in text and TITLE not in text


async def test_failed_request_of_the_real_client_is_named(db, monkeypatch) -> None:
    """The client catches the error itself and answers with no prices."""
    monkeypatch.setattr(Config, "DRY_RUN", True)
    client = DMarketAPIClient("ab" * 32, "cd" * 32)
    monkeypatch.setattr(client, "make_request", AsyncMock(side_effect=TimeoutError("down")))
    prices = await client.get_aggregated_prices("a8db", titles=[TITLE])
    text, _ = await _sell(monkeypatch, prices)
    assert NO_ANSWER in text and NO_BID not in text
    assert _row(db)[0] == "idle"


async def test_items_without_a_bid_do_not_use_up_the_places_of_sell(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", True)
    db.state_conn.execute("DELETE FROM virtual_inventory")
    for n in range(12):
        db.add_virtual_item(f"T{n}", 5.0, 0)
    bids = {f"T{n}": {"best_bid": 0.0 if n < 5 else 9.0, "best_ask": 10.0} for n in range(12)}
    text, _ = await _sell(monkeypatch, bids)
    listed = db.state_conn.execute("SELECT hash_name FROM virtual_inventory WHERE status = 'listed' ORDER BY id")
    assert [r["hash_name"] for r in listed] == ["T5", "T6", "T7", "T8", "T9"]  # still five at most
    assert "выставлено предметов: 5" in text


UNREAD = "список заявок не прочитан, попробуйте позже"
CROSSED = {"best_bid": 25.0, "best_ask": 20.0}


@pytest.mark.parametrize("dry_run", [False, True])
async def test_unread_buy_orders_are_no_price_to_sell_at(db, monkeypatch, dry_run) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", dry_run)
    text, client = await _sell(monkeypatch, {TITLE: dict(CROSSED)}, None)
    client.batch_create_offers_v2.assert_not_called()
    assert _row(db)[0] == "idle"
    assert UNREAD in text and TITLE in text


async def test_special_bid_with_an_ordinary_one_below(db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    await _sell(monkeypatch, {TITLE: dict(CROSSED)}, 15.0)
    assert _row(db) == ("listed", 15.0)


@pytest.mark.parametrize(("ordinary", "listed"), [(None, False), (15.0, True)])
async def test_auto_listing_waits_for_the_buy_orders(db, monkeypatch, caplog, ordinary, listed) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    monkeypatch.setattr(resale_prod, "price_db", db)
    prices = {TITLE: dict(CROSSED)}
    client = MagicMock(
        get_ordinary_bid=AsyncMock(return_value=ordinary),
        create_sell_offers_batch=AsyncMock(return_value={"offers": [{"id": "o1", "assetId": "a1"}]}),
    )
    monkeypatch.setattr(resale_prod, "_get_notifier", lambda: MagicMock(listed=AsyncMock()))
    await correct_crossed_bids(client, "a8db", prices)
    seller = _ResaleProdMixin()
    seller.client, seller._current_agg_prices = client, prices
    with caplog.at_level(logging.INFO, logger="SnipingBot"):
        await seller._prod_list_unlocked(db.get_virtual_inventory("idle"), "a8db")
    assert client.create_sell_offers_batch.called is listed
    assert _row(db)[0] == ("listed" if listed else "idle")
    assert any("buy orders" in r.getMessage() and "[RESALE]" in r.getMessage() for r in caplog.records) is not listed


async def test_normal_book_is_not_marked() -> None:
    prices = {TITLE: {"best_bid": 15.0, "best_ask": 20.0}}
    client = MagicMock(get_ordinary_bid=AsyncMock())
    await correct_crossed_bids(client, "a8db", prices)
    client.get_ordinary_bid.assert_not_called()
    assert prices == {TITLE: {"best_bid": 15.0, "best_ask": 20.0}}
