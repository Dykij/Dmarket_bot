"""Scanner and buyer on top of the real client: the whole path up to HTTP."""

from __future__ import annotations

import asyncio

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.core.target_sniping import scanner as scanner_mod
from src.core.target_sniping.core import SnipingLoop
from src.core.target_sniping.execution import _ExecutionMixin
from src.core.target_sniping.item_utils import get_item_title
from src.core.target_sniping.scanner import _ScannerMixin
from tests.contract.conftest import FakeDMarket
from tests.fixtures import dmarket_v2 as dm

OFFERS = "/marketplace-api/v2/offers"


@pytest.fixture
def scanner(client: DMarketAPIClient, monkeypatch: pytest.MonkeyPatch) -> _ScannerMixin:
    real_sleep = asyncio.sleep
    monkeypatch.setattr(scanner_mod.asyncio, "sleep", lambda _s: real_sleep(0))
    bot = _ScannerMixin()
    bot.client = client
    bot._dom_cache = {}
    return bot


async def test_cheapest_listing_is_found(scanner: _ScannerMixin, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", OFFERS, dm.offers_page(dm.market_offer("o1", "T", 1500), dm.market_offer("o2", "T", 1000)))
    found = await scanner._fetch_cheapest_listings("a8db", ["T"])
    assert [(f["offerId"], get_item_title(f)) for f in found] == [("o2", "T")]


async def test_doppler_phases_are_not_dropped(scanner: _ScannerMixin, dmarket: FakeDMarket) -> None:
    """The phase branch looked for `itemId`, which v2 offers do not have: every phase was lost."""
    title = "★ Karambit | Doppler (Factory New)"
    dmarket.answer("GET", OFFERS, *[dm.offers_page(dm.market_offer(f"o{i}", title)) for i in range(5)])
    found = await scanner._fetch_float_filtered_listings("a8db", [title])
    filters = [r[2]["treeFilters"] for r in dmarket.requests]
    assert filters[0].split(",")[:2] == ["floatPart[]=FN-0", "floatPart[]=FN-1"]
    assert [f["offerId"] for f in found] == [f"o{i}" for i in range(len(filters))]
    assert len(filters) > 1


def test_successful_buy_is_recognised() -> None:
    buys = [{"buy_offer": {"offerId": o}} for o in ("o1", "o2")]
    answer = dm.buy_response("TxSuccess", started={"o1": True, "o2": False})
    bought, items = _ExecutionMixin._parse_buy_response(_ExecutionMixin(), answer, buys)
    assert bought == {"o1"}
    assert items == []  # DMarket sends no item ids; the inventory sync links them later


async def test_rare_item_is_recognised_from_the_wire(
    scanner: _ScannerMixin, dmarket: FakeDMarket
) -> None:
    """HTTP answer -> scanner -> list price and the keep-forever flag."""
    title = "★ Karambit | Doppler (Factory New)"
    ruby = dm.market_offer("o1", title, cs2={"float": "0.0351", "paintSeed": 300, "phase": "ruby"})
    dmarket.answer("GET", OFFERS, dm.offers_page(ruby))
    (item,) = await scanner._fetch_cheapest_listings("a8db", [title])
    bot = SnipingLoop.__new__(SnipingLoop)
    assert bot._apply_value_detection_layers(item, title, 100.0, False) == (540.0, True)
