"""Own buy orders: real client -> HTTP -> spec check. Nothing here reaches DMarket."""

from __future__ import annotations

from typing import Any

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.api.dmarket_api_client import core as client_core
from tests.contract.conftest import FakeDMarket
from tests.contract.spec import response_errors

TITLE = "MAG-7 | Justice (Minimal Wear)"
LIST = "/marketplace-api/v2/user/targets"
CLOSED = "/marketplace-api/v1/user-targets/closed"
CREATE = "/marketplace-api/v1/user-targets/create"
DELETE = "/marketplace-api/v1/user-targets/delete"


def _answer(dmarket: FakeDMarket, method: str, path: str, payload: dict[str, Any]) -> None:
    assert response_errors(method, path, payload) == []
    dmarket.answer(method, path, payload)


async def test_the_list_is_in_cents(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    item = {
        "targetId": "t1", "title": TITLE, "amount": 2, "status": "TARGET_STATUS_ACTIVE", "priceCents": "639",
        "attributes": {"title": TITLE, "cs2": {"isAdvanced": False}},
    }
    _answer(dmarket, "GET", LIST, {
        "items": [item, {**item, "targetId": "t2", "status": "TARGET_STATUS_INACTIVE"}], "total": "2", "cursor": "",
    })
    page = await client.get_user_targets("a8db", title=TITLE, cursor="c+/=")
    assert [(t["targetId"], t["price_usd"], t["amount"], t["active"]) for t in page["objects"]] == [
        ("t1", 6.39, 2, True), ("t2", 6.39, 2, False),
    ]
    assert page["cursor"] is None
    assert dmarket.requests[0][2] == {"gameId": "a8db", "limit": "100", "cursor": "c+/=", "title": TITLE}


async def test_the_history_is_in_dollars(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    trade = {
        "OfferID": "o1", "TargetID": "t1", "AssetID": "a1", "Price": {"Currency": "USD", "Amount": 6.39},
        "Amount": "1", "Title": TITLE, "ClosedAt": "1795258947", "Status": "trade_protected", "FinalizationTime": "0",
    }
    _answer(dmarket, "GET", CLOSED, {"Trades": [trade], "Total": "1", "Cursor": "next"})
    page = await client.get_user_closed_targets()
    assert page["cursor"] == "next"
    assert page["objects"] == [{
        "targetId": "t1", "assetId": "a1", "title": TITLE, "status": "trade_protected", "price_usd": 6.39,
        "closed_at": 1795258947.0, "finalization_time": 0.0,
    }]


async def test_a_target_is_placed_in_dollars_and_removed(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    created = {"Result": [{"TargetID": "t1", "Successful": True}]}
    _answer(dmarket, "POST", CREATE, created)
    _answer(dmarket, "POST", DELETE, {"Result": [{"DeleteTarget": {"TargetID": "t1"}, "Successful": True}]})
    attrs = {"floatPartValue": "MW-0", "phase": "", "paintSeed": 661}
    assert await client.create_targets("a8db", [
        {"title": TITLE, "price_usd": 6.4000001}, {"title": TITLE, "price_usd": 7, "amount": 3, "attrs": attrs},
    ]) == created
    await client.delete_targets(["t1"])

    price = {"Currency": "USD", "Amount": 6.4}
    assert dmarket.requests[0][3] == {"GameID": "a8db", "Targets": [
        {"Amount": "1", "Price": price, "Title": TITLE},
        {"Amount": "3", "Price": {**price, "Amount": 7.0}, "Title": TITLE, "Attrs": attrs},
    ]}
    assert dmarket.requests[1][3] == {"Targets": [{"TargetID": "t1"}]}


@pytest.mark.parametrize("targets", [
    [], [{"title": TITLE, "price_usd": 1.0}] * 101,
    [{"title": TITLE, "price_usd": 0.004}], [{"title": TITLE, "price_usd": 1.0, "amount": 0}],
    [{"title": TITLE, "price_usd": 1.0, "amount": 101}],
])
async def test_a_wrong_target_is_not_sent(client: DMarketAPIClient, dmarket: FakeDMarket, targets: list) -> None:
    with pytest.raises(ValueError):
        await client.create_targets("a8db", targets)
    assert dmarket.requests == []


async def test_a_lost_answer_does_not_place_a_second_target(client: DMarketAPIClient, dmarket: FakeDMarket) -> None:
    dmarket.answer("POST", CREATE, (500, "down"))
    with pytest.raises(Exception):  # noqa: B017 - the type is checked in test_client_errors.py
        await client.create_targets("a8db", [{"title": TITLE, "price_usd": 1.0}])
    assert len(dmarket.requests) == 1


async def test_dry_run_places_and_removes_nothing(
    client: DMarketAPIClient, dmarket: FakeDMarket, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_core.Config, "DRY_RUN", True)
    assert (await client.create_targets("a8db", [{"title": TITLE, "price_usd": 1.0}]))["simulated"] is True
    assert (await client.delete_targets(["t1"]))["simulated"] is True
    assert dmarket.requests == []


def test_the_trading_code_does_not_use_targets() -> None:
    """Buying with own targets waits for the backtest and the owner's decision."""
    from pathlib import Path

    src = Path(client_core.__file__).parents[2]
    api = Path(client_core.__file__).parent
    names = ("create_targets", "delete_targets", "get_user_targets", "get_user_closed_targets")
    assert [p.name for p in src.rglob("*.py") if p.parent != api and any(n in p.read_text("utf-8") for n in names)] == []
