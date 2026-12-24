"""Real client -> HTTP -> spec check, for every endpoint the bot calls.

The `dmarket` fixture fails the test if a request has a wrong signature, path, parameter or body.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client import core as client_core
from tests.contract.conftest import FakeDMarket
from tests.contract.spec import SPEC
from tests.fixtures import dmarket_v2 as dm

OFFERS = "/marketplace-api/v2/offers"
TITLE = "★ StatTrak™ Karambit | Doppler (Factory New)"  # quotes, unicode and brackets to sign


async def test_balance(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", "/account/v1/balance", dm.balance(4391))
    assert await client.get_real_balance() == 43.91


async def test_market_offers(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", OFFERS, dm.offers_page(dm.market_offer(title=TITLE)))
    page = await client.get_market_items_v2(
        "a8db", title=TITLE, priceFrom="100", priceTo="5000", treeFilters="phase=ruby", cursor="c+/="
    )
    assert page["items"][0]["attributes"]["title"] == TITLE
    query = dmarket.requests[0][2]
    assert (query["title"], query["cursor"], query["offerType"]) == (TITLE, "c+/=", "dmarket")


async def test_aggregated_prices(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("POST", "/marketplace-api/v1/aggregated-prices", dm.aggregated_prices(A=(90, 3, 100, 4)))
    prices = await client.get_aggregated_prices("a8db", titles=["A"] * 150)
    assert prices == {"A": {"best_bid": 0.9, "bid_count": 3, "best_ask": 1.0, "ask_count": 4}}
    assert [len(r[3]["filter"]["titles"]) for r in dmarket.requests] == [100, 50]


async def test_ordinary_bid(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    path = f"/marketplace-api/v1/targets-by-title/a8db/{TITLE}"
    orders = [
        {"amount": "1", "price": "2700", "title": TITLE, "attributes": {"phase": "ruby"}},
        {"amount": "4", "price": "1850", "title": TITLE, "attributes": {}},
    ]
    dmarket.answer("GET", path, {"orders": orders})
    assert await client.get_ordinary_bid("a8db", TITLE) == 18.5


async def test_last_sales(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", "/trade-aggregator/v1/last-sales", dm.last_sales(("10.50", 1795258947, "Target")))
    sales = await client.get_last_sales("a8db", TITLE, limit=500)
    assert [(s["price"], s["timestamp"], s["side"]) for s in sales] == [(10.5, 1795258947.0, -1)]
    assert dmarket.requests[0][2]["limit"] == "20"


async def test_customized_fees(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", "/exchange/v1/customized-fees", dm.customized_fees(A="0.02"))
    assert await client.get_low_fee_items("a8db") == [{"title": "A", "fee_rate": 0.02}]
    fees = await client.get_customized_fees_all("a8db")
    assert fees["defaultFee"]["fraction"] == "0.1"
    assert [f["title"] for f in fees["reducedFees"]] == ["A"]
    assert [r[2]["offerType"] for r in dmarket.requests] == ["dmarket", "dmarket"]


async def test_inventory_follows_the_cursor(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    path = "/marketplace-api/v2/user/inventory"
    item = {"attributes": {"id": "a1", "title": "T", "status": "default"}, "inMarket": True}
    dmarket.answer("GET", path, {"items": [item], "cursor": "n"}, {"items": [item], "cursor": ""})
    assert (await client.get_user_inventory("a8db"))["objects"][0]["assetId"] == "a1"
    dmarket.answer("GET", path, {"items": [item], "cursor": "n"}, {"items": [item], "cursor": ""})
    assert len(await client.get_user_inventory_detailed("a8db")) == 2
    assert dmarket.requests[-1][2]["cursor"] == "n"


async def test_user_offers(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", "/marketplace-api/v2/user/offers", dm.offers_page(dm.market_offer("o1", "T", 1234)))
    for method in (client.get_user_offers, client.get_user_offers_v2):
        offer = (await method("a8db"))["objects"][0]
        assert (offer["offerId"], offer["title"], offer["price"]) == ("o1", "T", {"USD": "1234"})


async def test_closed_offers(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("GET", "/marketplace-api/v1/user-offers/closed", dm.closed_offers({"Status": "reverted"}))
    sale = (await client.get_user_closed_offers("a8db", cursor="c"))["objects"][0]
    assert (sale["status"], sale["price_usd"], sale["fee_percent"]) == ("reverted", 12.0, 0.05)


async def test_write_requests(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    """Bodies of the money-moving requests, sent to the local server only."""
    done = dm.batch_result(("o1", "a1"))
    for action in ("batchCreate", "batchUpdate", "batchDelete"):
        dmarket.answer("POST", f"{OFFERS}:{action}", done)
    dmarket.answer("PATCH", "/exchange/v1/offers-buy", dm.buy_response(started={"o1": True}))

    assert await client.create_sell_offers_batch("a8db", [{"item_id": "a1", "price_usd": 10.64}]) == done
    assert await client.batch_edit_offers_v2([{"offer_id": "o1", "new_price_usd": 10.64}]) == done
    assert await client.batch_delete_offers_v2(["o1"]) == done
    bought = await client.buy_items([{"offerId": "o1", "price": {"amount": "1064", "currency": "USD"}}])
    assert bought["status"] == "TxSuccess"

    bodies = [r[3] for r in dmarket.requests]
    assert bodies[0] == {"requests": [{"assetId": "a1", "priceCents": 1064, "offerType": "dmarket"}]}
    assert bodies[1] == {"requests": [{"offerId": "o1", "priceCents": 1064}]}
    assert bodies[3]["offers"][0]["type"] == "dmarket"


async def test_dry_run_never_sends_a_write(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DRY_RUN answers writes locally and still reads from the API for real."""
    monkeypatch.setattr(client_core.Config, "DRY_RUN", True)
    await client.batch_create_offers_v2([{"asset_id": "a", "price_usd": 1.0}])
    await client.batch_edit_offers_v2([{"offer_id": "o", "new_price_usd": 1.0}])
    await client.batch_delete_offers_v2(["o"])
    await client.buy_items([{"offerId": "o", "price": {"amount": "1", "currency": "USD"}}])
    assert dmarket.requests == []

    dmarket.answer("GET", "/account/v1/balance", dm.balance(500))
    dmarket.answer("POST", "/marketplace-api/v1/aggregated-prices", dm.aggregated_prices(A=(1, 1, 2, 1)))
    assert await client.get_real_balance() == 5.0
    assert "A" in await client.get_aggregated_prices("a8db", titles=["A"])
    assert len(dmarket.requests) == 2


def test_every_used_endpoint_is_in_the_spec() -> None:
    """The client has no path outside the spec subset (and the subset has no unused endpoint)."""
    import re
    from pathlib import Path

    source: Any = "".join(p.read_text() for p in Path(client_core.__file__).parent.glob("*.py"))
    used = set(re.findall(r'"(/(?:account|exchange|marketplace-api|trade-aggregator)/[^"]+)"', source))
    assert used == set(SPEC["paths"])
