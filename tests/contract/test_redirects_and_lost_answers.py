"""A redirect is not followed, and an answer that DMarket did not give is not taken for a refusal.

The real client talks to a local server, the database is a real SQLite, the key is fake.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiohttp import web

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client.exceptions import DMarketResponseError
from src.core.target_sniping.position_guard import _PositionGuardMixin
from src.core.target_sniping.resale_prod import _ResaleProdMixin
from src.db.price_history.core import PriceHistoryDB
from tests.contract.conftest import FakeDMarket
from tests.unit.test_sell_path_ownership import _own, _row, db  # noqa: F401  (db is a fixture)

BALANCE = ("GET", "/account/v1/balance")
CREATE = ("POST", "/marketplace-api/v2/offers:batchCreate")
UPDATE = ("POST", "/marketplace-api/v2/offers:batchUpdate")
BUY = ("PATCH", "/exchange/v1/offers-buy")
BODIES = {
    BALANCE: None,
    CREATE: {"requests": [{"assetId": "a1", "priceCents": 100}]},
    BUY: {"offers": [{"offerId": "o1", "price": {"amount": "100", "currency": "USD"}, "type": "dmarket"}]},
}
REFUSAL = (400, {"code": "BadRequest", "message": "wrong price"})
Elsewhere = tuple[str, list[web.Request]]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("request_line", BODIES, ids=["balance", "listing", "buy"])
async def test_a_redirect_takes_the_key_nowhere(
    client: DMarketAPIClient, dmarket: FakeDMarket, elsewhere: Elsewhere,
    request_line: tuple[str, str], status: int,
) -> None:
    url, reached = elsewhere
    dmarket.answer(*request_line, ("redirect", status, url))

    with pytest.raises(DMarketResponseError) as caught:
        await client.make_request(*request_line, body=BODIES[request_line])

    assert [(r.method, r.path, r.headers.get("X-Api-Key")) for r in reached] == []
    assert (caught.value.status, len(dmarket.requests)) == (status, 1)


@pytest.fixture(params=["unreadable", 302, 307])
def lost_answer(request: pytest.FixtureRequest, elsewhere: Elsewhere) -> tuple[Any, ...]:
    """DMarket did not say what became of the request."""
    return ("unreadable",) if request.param == "unreadable" else ("redirect", request.param, elsewhere[0])


def _guard(client: DMarketAPIClient, monkeypatch: pytest.MonkeyPatch) -> _PositionGuardMixin:
    prices = {title: {"best_bid": 8.0, "best_ask": 9.0} for title in "AB"}
    monkeypatch.setattr(client, "get_aggregated_prices", AsyncMock(return_value=prices))
    guard = _PositionGuardMixin()
    guard.client = client
    return guard


async def test_liquidation_does_not_list_again_after_a_lost_answer(
    client: DMarketAPIClient, dmarket: FakeDMarket, db: PriceHistoryDB,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch, lost_answer: tuple[Any, ...],
) -> None:
    rows = [_own(db, "A", 10.0, "a1"), _own(db, "B", 10.0, "a2")]
    dmarket.answer(*CREATE, lost_answer)

    result = await _guard(client, monkeypatch).emergency_liquidate_all("a8db")

    assert len(dmarket.requests) == 1
    assert (result["liquidated"], result["errors"], result["unknown"]) == (0, 0, ["A", "B"])
    assert [_row(db, row)["status"] for row in rows] == ["idle", "idle"]


async def test_lost_answer_to_a_new_price_is_unknown(
    client: DMarketAPIClient, dmarket: FakeDMarket, db: PriceHistoryDB,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch, lost_answer: tuple[Any, ...],
) -> None:
    _own(db, "A", 10.0, "a1", "o1")
    dmarket.answer(*UPDATE, lost_answer)

    result = await _guard(client, monkeypatch).emergency_liquidate_all("a8db")

    assert (result["liquidated"], result["errors"], result["unknown"]) == (0, 0, ["A"])


async def test_refused_batch_is_still_listed_one_by_one(
    client: DMarketAPIClient, dmarket: FakeDMarket, db: PriceHistoryDB,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listed, refused = _own(db, "A", 10.0, "a1"), _own(db, "B", 10.0, "a2")
    dmarket.answer(*CREATE, REFUSAL, {"offers": [{"id": "o1", "assetId": "a1"}]}, REFUSAL)

    result = await _guard(client, monkeypatch).emergency_liquidate_all("a8db")

    sent = [[r["assetId"] for r in body["requests"]] for *_, body in dmarket.requests]
    assert sent == [["a1", "a2"], ["a1"], ["a2"]]
    assert (result["liquidated"], result["errors"], result["unknown"]) == (1, 1, [])
    assert [_row(db, row)["status"] for row in (listed, refused)] == ["listed", "idle"]


async def _list_unlocked(client: DMarketAPIClient, database: PriceHistoryDB) -> dict[str, Any]:
    """Automatic listing of one item; returns its row."""
    row = _own(database, "A", 10.0, "a1")
    bot = _ResaleProdMixin()
    bot.client = client
    bot._current_agg_prices = {"A": {"best_bid": 50.0, "best_ask": 55.0}}
    await bot._prod_list_unlocked(database.get_virtual_inventory("idle"), "a8db")
    return _row(database, row)


async def test_lost_answer_to_a_listing_is_not_recorded_as_a_refusal(
    client: DMarketAPIClient, dmarket: FakeDMarket, db: PriceHistoryDB,  # noqa: F811
    lost_answer: tuple[Any, ...],
) -> None:
    dmarket.answer(*CREATE, lost_answer)
    row = await _list_unlocked(client, db)
    assert (row["status"], row["list_error"], len(dmarket.requests)) == ("idle", None, 1)


async def test_refused_listing_is_recorded(
    client: DMarketAPIClient, dmarket: FakeDMarket, db: PriceHistoryDB,  # noqa: F811
) -> None:
    dmarket.answer(*CREATE, REFUSAL)
    row = await _list_unlocked(client, db)
    assert row["status"] == "idle"
    assert "wrong price" in row["list_error"]
