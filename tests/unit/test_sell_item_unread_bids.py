"""Unread buy orders are no price to sell at: /sell_item and auto-listing in DRY_RUN."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import types

from src.config import Config
from src.core.target_sniping import resale_dry
from src.core.target_sniping.crossed_bids import correct_crossed_bids
from src.db.price_history.core import PriceHistoryDB
from src.telegram.control_bot.callback_data import SellItemCallback
from src.telegram.control_bot.commands import sell_item

TITLE = "AK-47 | Redline (Field-Tested)"
UNREAD = "Список заявок не прочитан, попробуйте позже."


@pytest.fixture
def db(tmp_path, monkeypatch):
    db = PriceHistoryDB(state_db=str(tmp_path / "s.db"), history_db=str(tmp_path / "h.db"))
    db.add_virtual_item(TITLE, 10.0, 0)
    db.attach_dm_item_id(1, "a1")
    monkeypatch.setattr("src.db.price_history.price_db", db)
    monkeypatch.setattr("src.core.target_sniping.position_guard.price_db", db)
    monkeypatch.setattr("src.core.target_sniping.position_guard._get_notifier", lambda: MagicMock(sell=AsyncMock()))
    monkeypatch.setattr(resale_dry, "price_db", db)
    monkeypatch.setattr(Config, "DRY_RUN", True)
    yield db
    db.close()


def _client(ordinary: float | None) -> MagicMock:
    return MagicMock(
        get_aggregated_prices=AsyncMock(side_effect=lambda *_, **__: {TITLE: {"best_bid": 25.0, "best_ask": 20.0}}),
        get_ordinary_bid=AsyncMock(return_value=ordinary),
    )


def _status(db: PriceHistoryDB) -> tuple[str, float | None]:
    return tuple(db.state_conn.execute("SELECT status, sell_price FROM virtual_inventory").fetchone())


@pytest.mark.parametrize(("ordinary", "said", "sell"), [
    (None, UNREAD, False), (15.0, "Лучший спрос (bid): $15.00", True), (0.0, "Нет текущего спроса", False),
])
async def test_preview(db, ordinary, said, sell) -> None:
    text, keyboard = await sell_item.prepare_sell_item(_client(ordinary), 1)
    assert said in text
    actions = [SellItemCallback.unpack(b.callback_data).action for row in keyboard.inline_keyboard for b in row]
    assert ("yes" in actions) is sell
    assert "no" in actions


@pytest.mark.parametrize(("ordinary", "reason", "row"), [
    (None, "bid_unknown", ("idle", None)), (15.0, "ok", ("sold", 15.0)), (0.0, "no_bid", ("idle", None)),
])
async def test_confirmed_sale(db, ordinary, reason, row) -> None:
    result = await sell_item.execute_sell_item(_client(ordinary), 1)
    assert (result["reason"], result["sold"]) == (reason, int(reason == "ok"))
    assert _status(db)[0] == row[0]
    if reason == "ok":
        assert _status(db) == row


async def test_owner_is_told_why_the_sale_did_not_happen(db, monkeypatch) -> None:
    shown = AsyncMock()
    monkeypatch.setattr(sell_item, "show_result", shown)
    monkeypatch.setattr(sell_item, "tell", AsyncMock())
    monkeypatch.setattr(sell_item, "edit_text", MagicMock())
    monkeypatch.setattr(sell_item, "press_is_fresh", AsyncMock(return_value=True))
    monkeypatch.setattr(sell_item.state, "client", _client(None))
    callback = MagicMock(message=MagicMock(spec=types.Message))
    await sell_item.cb_sell_item_confirm.__wrapped__(callback, SellItemCallback(action="yes", row_id=1))
    assert UNREAD in shown.await_args.args[1]
    assert _status(db)[0] == "idle"


@pytest.mark.parametrize(("ordinary", "status"), [(None, "idle"), (15.0, "listed")])
async def test_auto_listing_in_dry_run_waits_for_the_buy_orders(db, caplog, ordinary, status) -> None:
    prices = {TITLE: {"best_bid": 25.0, "best_ask": 20.0}}
    await correct_crossed_bids(_client(ordinary), "a8db", prices)
    seller = resale_dry._ResaleDryMixin()
    seller._current_agg_prices = prices
    with caplog.at_level(logging.INFO, logger="SnipingBot"):
        await seller._dry_list_unlocked(db.get_virtual_inventory("idle"), "a8db")
    assert _status(db)[0] == status
    assert any("buy orders not read" in r.getMessage() for r in caplog.records) is (status == "idle")
