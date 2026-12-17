"""Offer search against a market that behaves like the spec: prefix titles, order, limit."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.target_sniping import execution_prepare, scanner
from src.core.target_sniping.execution_prepare import _BatchPrepareMixin
from src.core.target_sniping.scanner import _ScannerMixin
from tests.fixtures import dmarket_v2 as dm

TITLE = "AK-47 | Redline"


class _Market:
    """Without orderBy the offers come in the stored order, as the spec promises no other."""

    def __init__(self, *offers: dict[str, Any]) -> None:
        self.offers = offers

    async def get_market_items_v2(self, _game: str, limit: int = 100, **f: Any) -> dict[str, Any]:
        found = [o for o in self.offers if o["attributes"]["title"].startswith(f["title"])]
        if "priceTo" in f:
            found = [o for o in found if int(o["priceCents"]) <= int(f["priceTo"])]
        if f.get("orderBy") == "price":
            found.sort(key=lambda o: int(o["priceCents"]), reverse=f.get("orderDir") == "desc")
        return dm.offers_page(*found[:limit])


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    monkeypatch.setattr(scanner.asyncio, "sleep", AsyncMock())


async def _cheapest(*offers: dict[str, Any]) -> list[str]:
    bot = _ScannerMixin()
    bot.client = _Market(*offers)
    return [o["offerId"] for o in await bot._fetch_cheapest_listings("a8db", [TITLE])]


async def test_cheapest_offer_beyond_the_first_hundred_is_found() -> None:
    pricey = [dm.market_offer(f"p{i}", TITLE, 2000 + i) for i in range(150)]
    assert await _cheapest(*pricey, dm.market_offer("best", TITLE, 900)) == ["best"]


async def test_other_title_with_the_same_prefix_is_not_taken() -> None:
    other = dm.market_offer("other", TITLE + " (Battle-Scarred)", 100)
    assert await _cheapest(other, dm.market_offer("mine", TITLE, 900)) == ["mine"]


UNUSABLE = [
    {**dm.market_offer("bad", TITLE, 100), "locked": True},
    dm.market_offer("bad", TITLE, 100, saleRestricted=True),
    dm.market_offer("bad", TITLE, 100, overstocked=True),
    dm.market_offer("bad", TITLE, 100, sellUnavailable=True),
]


@pytest.mark.parametrize("bad", UNUSABLE)
async def test_offer_that_cannot_be_bought_or_resold_is_skipped(bad) -> None:
    assert await _cheapest(bad, dm.market_offer("good", TITLE, 900)) == ["good"]


async def _verified(monkeypatch, offer_id: str, price: float, *offers: dict[str, Any]) -> list[str]:
    db = MagicMock()
    db.run_in_thread = AsyncMock(side_effect=lambda fn, *a, **k: fn(*a, **k))
    db.get_virtual_inventory.return_value = []
    db.get_total_equity.return_value = {"count": 0, "assets": 0.0}
    monkeypatch.setattr(execution_prepare, "price_db", db)
    bot = _BatchPrepareMixin()
    bot.client = _Market(*offers)
    bot.liquidity = MagicMock()
    bot._failed_offer_ids, bot._permanent_failures = {}, set()
    buy = {"title": TITLE, "item_id": offer_id, "base_price": price, "buy_offer": {"offerId": offer_id}}
    ready, _ = await bot._prepare_execution_batch(instant_buys=[buy], current_balance=100.0, game_id="a8db")
    return [b["item_id"] for b in ready]


async def test_chosen_offer_is_found_again_before_the_buy(monkeypatch) -> None:
    offers = [dm.market_offer(f"o{i}", TITLE, 1500 - i * 10) for i in range(20)]
    assert await _verified(monkeypatch, "o19", 13.10, *offers) == ["o19"]


async def test_price_growth_over_five_percent_still_blocks(monkeypatch) -> None:
    assert await _verified(monkeypatch, "o1", 10.0, dm.market_offer("o1", TITLE, 1050)) == ["o1"]
    assert await _verified(monkeypatch, "o1", 10.0, dm.market_offer("o1", TITLE, 1051)) == []


@pytest.mark.parametrize("bad", UNUSABLE)
async def test_offer_that_became_unusable_is_not_bought(monkeypatch, bad) -> None:
    assert await _verified(monkeypatch, "bad", 1.0, bad) == []
