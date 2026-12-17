"""What counts as an asset, and what happens to items DMarket refused to list."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.target_sniping import resale_prod
from src.core.target_sniping.resale_constants import LIST_RETRY_SECONDS
from src.core.target_sniping.resale_prod import _ResaleProdMixin
from src.core.target_sniping.resale_results import _min_list_price
from src.db.price_history.core import PriceHistoryDB
from src.telegram.control_bot.formatters import format_profits_summary
from src.utils import clock

NOW = 1_800_000_000.0


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PriceHistoryDB]:
    database = PriceHistoryDB(state_db=str(tmp_path / "s.db"), history_db=str(tmp_path / "h.db"))
    monkeypatch.setattr(resale_prod, "price_db", database)
    yield database
    database.close()


def test_items_missing_from_the_real_inventory_are_not_capital(db: PriceHistoryDB) -> None:
    for status, price in (("idle", 1.0), ("listed", 2.0), ("selling", 4.0),
                          ("sold", 8.0), ("phantom", 16.0), ("failed", 32.0)):
        db.add_virtual_item("T", price, 0)
        db.state_conn.execute(
            "UPDATE virtual_inventory SET status = ? WHERE id = (SELECT MAX(id) FROM virtual_inventory)",
            (status,),
        )
    equity = db.get_total_equity(100.0)
    assert (equity["assets"], equity["count"], equity["total"]) == (7.0, 3, 107.0)
    assert db.calculate_vwap("T") == pytest.approx(7 / 3)


async def test_refused_item_is_listed_again_after_the_pause(db: PriceHistoryDB, monkeypatch) -> None:
    now = [NOW]
    monkeypatch.setattr(clock, "now_ts", lambda: now[0])
    monkeypatch.setattr(resale_prod, "_get_notifier", lambda: MagicMock(listed=AsyncMock()))
    db.add_virtual_item("Item", 10.0, 0)
    db.attach_dm_item_id(1, "dm_1")
    refusal = {"offers": [], "failed": [{"assetId": "dm_1", "code": "PriceTooLow", "message": "no"}]}
    success = {"offers": [{"id": "off_1", "assetId": "dm_1"}], "failed": []}

    seller = _ResaleProdMixin()
    seller._current_agg_prices = {"Item": {"best_bid": 15.0, "best_ask": 16.0}}
    seller.client = MagicMock(create_sell_offers_batch=AsyncMock(side_effect=[refusal, refusal, success]))

    async def cycle(after: float) -> int:
        now[0] += after
        await seller._prod_list_unlocked(db.get_virtual_inventory("idle"), "a8db")
        return seller.client.create_sell_offers_batch.await_count

    assert await cycle(0) == 1
    assert await cycle(60) == 1                       # the pause starts here
    assert await cycle(LIST_RETRY_SECONDS) == 2       # tried again, refused again
    assert await cycle(60) == 2                       # a new pause
    assert await cycle(LIST_RETRY_SECONDS) == 3
    assert [r["dm_offer_id"] for r in db.get_virtual_inventory("listed")] == ["off_1"]


async def test_item_with_an_unknown_price_is_reported_and_not_sold(db: PriceHistoryDB, caplog) -> None:
    seller = _ResaleProdMixin()
    seller._current_agg_prices = {"Own item": {"best_bid": 15.0, "best_ask": 16.0}}
    seller.client = MagicMock(
        get_user_inventory=AsyncMock(return_value={
            "objects": [{"itemId": "dm_9", "title": "Own item", "inMarket": True}], "cursor": None,
        }),
        create_sell_offers_batch=AsyncMock(),
    )
    assert await seller._sync_real_inventory("a8db") == 1
    assert "buy price unknown" in caplog.text
    await seller._prod_list_unlocked(db.get_virtual_inventory("idle"), "a8db")
    seller.client.create_sell_offers_batch.assert_not_awaited()


@pytest.mark.parametrize("fee", [0.02, 0.10])
def test_unrealized_profit_is_what_the_minimum_list_price_nets(fee: float) -> None:
    from src.core.target_sniping.resale_constants import LIST_MIN_MARGIN_PCT

    net = _min_list_price(50.0, LIST_MIN_MARGIN_PCT, fee) * (1 - fee) - 50.0
    text = format_profits_summary([], [{"buy_price": 50.0}], [])
    assert f"Estimated value: `${net:+.2f}`" in text
