"""The bot buys only because of a bid above the ask: that bid must be real for the item it buys."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.api.dmarket_api_client.backoff import breaker_group
from src.api.dmarket_api_client.market import _MarketMixin
from src.core.target_sniping.crossed_bids import correct_crossed_bids
from src.core.target_sniping.cycle_orchestrator import CycleOrchestrator
from src.core.target_sniping.filter import _FilterMixin
from tests.fixtures import dmarket_v2 as dm
from tests.unit._cycle_helpers import _make_ctx, _make_orchestrator
from tests.unit._filter_helpers import _make_item, _make_mixin, _patch_filter

TITLE = "MAG-7 | Justice (Minimal Wear)"


def _order(cents: int, **attributes):
    return {"amount": "1", "price": str(cents), "title": TITLE, "attributes": attributes}


def _client(answer) -> _MarketMixin:
    client = _MarketMixin()
    client.make_request = AsyncMock(side_effect=[answer])  # type: ignore[method-assign]
    return client


@pytest.mark.asyncio
@pytest.mark.parametrize("special", [
    {"floatPartValue": "MW-0"}, {"phase": "ruby"}, {"paintSeed": 661},
    # the same demands as the list of own targets and last-sales write them
    {"cs2": {"category": "CATEGORY_NORMAL", "floatPart": "FLOAT_PART_MW_0"}}, {"phaseTitle": "PHASE_TITLE_RUBY"},
    {"isAdvanced": True}, {"cs2": {"isAdvanced": True, "phase": "", "paintSeed": 0}},
    {"sticker": "Natus Vincere"},  # a name we do not know
])
async def test_an_order_for_a_special_copy_is_not_an_ordinary_bid(special):
    client = _client({"orders": [_order(270, **special), _order(180), _order(170)]})
    assert await client.get_ordinary_bid("a8db", TITLE) == 1.80
    client.make_request.assert_awaited_once_with(
        "GET", f"/marketplace-api/v1/targets-by-title/a8db/{TITLE}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", [
    {}, {"exterior": "Minimal Wear"}, {"floatPartValue": "", "phase": None, "paintSeed": 0}, {"paintSeed": "any"},
    {"title": TITLE, "quality": "QUALITY_MIL_SPEC", "cs2": {
        "exterior": "EXTERIOR_MINIMAL_WEAR", "floatPart": "FLOAT_PART_UNSPECIFIED", "phase": "", "paintSeed": 0,
        "isAdvanced": False,
    }},
])
async def test_an_order_without_demands_is_an_ordinary_bid(empty):
    assert await _client({"orders": [_order(270, **empty), _order(180)]}).get_ordinary_bid("a8db", TITLE) == 2.70


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, expected", [
    ({"orders": []}, 0.0), ({"orders": [_order(270, phase="ruby")]}, 0.0),
    ({}, None), (TimeoutError(), None), ({"orders": [{"price": "junk"}]}, None),
])
async def test_no_ordinary_order_is_not_the_same_as_no_answer(answer, expected):
    assert await _client(answer).get_ordinary_bid("a8db", TITLE) == expected


@pytest.mark.asyncio
async def test_orders_of_another_item_are_not_a_bid():
    """A title encoded twice in the path gets 200 and the orders of another item."""
    foreign = {**_order(999), "title": "AWP | Asiimov (Field-Tested)"}
    assert await _client({"orders": [_order(180), foreign]}).get_ordinary_bid("a8db", TITLE) is None


def test_a_failing_order_list_does_not_stop_selling():
    assert breaker_group(f"/marketplace-api/v1/targets-by-title/a8db/{TITLE}") == "statistics"
    assert breaker_group("/marketplace-api/v1/aggregated-prices") == "market"


@pytest.mark.asyncio
@pytest.mark.parametrize("ordinary, expected", [(1.80, 1.80), (2.70, 2.70), (3.00, 2.70), (0.0, 0.0), (None, 2.00)])
async def test_a_crossed_bid_is_replaced(ordinary, expected):
    client = MagicMock(get_ordinary_bid=AsyncMock(return_value=ordinary))
    prices = {TITLE: {"best_ask": 2.00, "best_bid": 2.70}}
    await correct_crossed_bids(client, "a8db", prices)
    assert prices[TITLE]["best_bid"] == expected


@pytest.mark.asyncio
async def test_a_normal_book_costs_no_request():
    client = MagicMock(get_ordinary_bid=AsyncMock())
    prices = {"a": {"best_ask": 2.00, "best_bid": 2.00}, "b": {"best_ask": 0.0, "best_bid": 1.0}}
    await correct_crossed_bids(client, "a8db", prices)
    client.get_ordinary_bid.assert_not_awaited()


def _found(orch, *offers, price_range):
    ctx = _make_ctx()
    ctx.items = list(offers)
    ctx.price_range_ids = set(price_range)
    orch._current_agg_prices = {TITLE: {"best_ask": 1.00, "best_bid": 1.80}}
    return ctx


@pytest.mark.asyncio
async def test_a_dear_offer_of_the_price_range_scan_gives_way_to_the_cheapest():
    orch = _make_orchestrator()
    cheap = dm.market_offer("cheap", TITLE, price_cents=100)
    orch._fetch_cheapest_listings = AsyncMock(return_value=[cheap])
    ctx = _found(orch, dm.market_offer("dear", TITLE, price_cents=125), price_range={"dear"})
    await CycleOrchestrator._add_prices_of_found_items(orch, ctx)
    assert ctx.items == [cheap]


@pytest.mark.asyncio
async def test_a_dear_offer_of_the_float_scan_stays():
    orch = _make_orchestrator()
    low_float = dm.market_offer("low-float", TITLE, price_cents=125)
    ctx = _found(orch, low_float, price_range=set())
    await CycleOrchestrator._add_prices_of_found_items(orch, ctx)
    assert ctx.items == [low_float]
    orch._fetch_cheapest_listings.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("price_cents, bought", [(1200, False), (1000, True)])
async def test_a_float_premium_does_not_justify_a_buy_above_the_bid(price_cents, bought):
    """Bid 13.00 returns 11.70 after a 10% fee; the premium of 1.15 is never asked for when selling."""
    mixin = _make_mixin()
    mixin._calculate_float_premium = MagicMock(return_value=1.15)
    prices = {"AK-47 | Redline": {"best_bid": 13.0, "best_ask": 10.0, "bid_count": 9, "ask_count": 9}}
    with (
        patch("src.core.target_sniping.buy_decision.get_sell_fee_rate", return_value=0.10),
        _patch_filter(cfg={"FLOAT_PREMIUM_ENABLED": True}),
    ):
        result = await _FilterMixin._evaluate_candidate(
            mixin,
            item=_make_item(price_cents=price_cents), game_id="a8db", agg_prices=prices,
            current_balance=100.0, current_margin=0.06,
        )
    assert (result is not None) is bought
