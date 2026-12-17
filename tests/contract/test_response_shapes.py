"""Every mock builder and every saved DMarket sample matches the official spec."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.contract.spec import request_errors, response_errors
from tests.fixtures import dmarket_v2 as dm

FIXTURES = Path(__file__).parents[1] / "fixtures"
OFFERS = "/marketplace-api/v2/offers"

BUILDERS: list[tuple[str, str, Any]] = [
    ("GET", OFFERS, dm.offers_page(dm.market_offer())),
    ("GET", "/marketplace-api/v2/user/offers", dm.offers_page(dm.market_offer())),
    ("PATCH", "/exchange/v1/offers-buy", dm.buy_response(started={"offer_001": True})),
    ("GET", "/account/v1/balance", dm.balance()),
    ("POST", "/marketplace-api/v1/aggregated-prices", dm.aggregated_prices(A=(90, 3, 100, 4))),
    ("POST", f"{OFFERS}:batchCreate", dm.batch_result(("o", "a"), failed=[{"assetId": "b", "code": "X"}])),
    ("POST", f"{OFFERS}:batchUpdate", dm.batch_result(("o", "a"), failed=[{"offerId": "b", "code": "X"}])),
    ("POST", f"{OFFERS}:batchDelete", dm.batch_result(("o", "a"))),
    ("GET", "/trade-aggregator/v1/last-sales", dm.last_sales(("10.50", 1795258947, "Offer"))),
    ("GET", "/exchange/v1/customized-fees", dm.customized_fees(A="0.02")),
    ("GET", "/marketplace-api/v1/user-offers/closed", dm.closed_offers({})),
]
# Live read-only answers with ids replaced (customized-fees: made by hand from the spec)
SAMPLES = [
    ("GET", OFFERS, "dmarket_v2_offers_sample.json"),
    ("POST", "/marketplace-api/v1/aggregated-prices", "dmarket_aggregated_prices_sample.json"),
    ("GET", "/marketplace-api/v2/user/inventory", "dmarket_v2_user_inventory_sample.json"),
    ("GET", "/exchange/v1/customized-fees", "dmarket_customized_fees_sample.json"),
]


@pytest.mark.parametrize(("method", "path", "payload"), BUILDERS, ids=[f"{m} {p}" for m, p, _ in BUILDERS])
def test_mock_builder_matches_spec(method: str, path: str, payload: Any) -> None:
    assert response_errors(method, path, payload) == []


@pytest.mark.parametrize(("method", "path", "name"), SAMPLES)
def test_saved_sample_matches_spec(method: str, path: str, name: str) -> None:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert response_errors(method, path, payload) == []


def test_validator_rejects_what_dmarket_would_reject() -> None:
    """The checker itself must fail on bad data, otherwise the tests above prove nothing."""
    assert response_errors("GET", OFFERS, {"items": {}})
    assert response_errors("PATCH", "/exchange/v1/offers-buy", {"status": "OK"})
    assert request_errors("GET", OFFERS, {"gameId": "a8db"}, None) == ["query limit: required"]
    assert request_errors("GET", OFFERS, {"gameId": "a8db", "limit": "101"}, None)
    assert request_errors("GET", OFFERS, {"gameId": "a8db", "limit": "1", "days": "7"}, None)
    assert request_errors("POST", f"{OFFERS}:batchUpdate", {}, {"requests": [{"priceCents": "1.5"}]})
    assert request_errors("GET", "/exchange/v1/market/items", {}, None)
