"""Builders of DMarket Trading API v2.0.0 responses for tests.

Use these instead of hand-written dicts: tests/contract/test_response_shapes.py checks every
builder against the official spec, so a mock cannot drift to a shape DMarket never sends
(the removed v1 shape {"objects": [{"itemId", "price": {"USD"}}]} hid two scanner bugs).
"""

from __future__ import annotations

from typing import Any


def market_offer(
    offer_id: str = "offer_001",
    title: str = "AK-47 | Redline (Field-Tested)",
    price_cents: int = 1000,
    **attributes: Any,
) -> dict[str, Any]:
    """One element of `items` in GET /marketplace-api/v2/offers."""
    return {
        "offerId": offer_id,
        "priceCents": str(price_cents),
        "offerType": "dmarket",
        "attributes": {"id": f"asset_{offer_id}", "title": title, "gameId": "a8db", **attributes},
    }


def offers_page(*offers: dict[str, Any], cursor: str = "") -> dict[str, Any]:
    """GET /marketplace-api/v2/offers and /marketplace-api/v2/user/offers."""
    return {"items": list(offers), "total": str(len(offers)), "cursor": cursor}


def buy_response(
    status: str = "TxSuccess",
    started: dict[str, bool] | None = None,
    fail_code: str = "",
) -> dict[str, Any]:
    """PATCH /exchange/v1/offers-buy. DMarket returns no item ids here."""
    return {
        "orderId": "order_001",
        "txId": "tx_001",
        "status": status,
        "dmOffersFailReason": {"code": fail_code},
        "dmOffersStatus": {oid: {"started": ok} for oid, ok in (started or {}).items()},
    }


def balance(usd_cents: int = 10000) -> dict[str, str]:
    """GET /account/v1/balance: cents as strings."""
    return {
        "usd": str(usd_cents),
        "usdAvailableToWithdraw": str(usd_cents),
        "dmc": "0",
        "dmcAvailableToWithdraw": "0",
    }


def aggregated_prices(**titles: tuple[int, int, int, int]) -> dict[str, Any]:
    """POST /marketplace-api/v1/aggregated-prices; title=(bid_cents, bids, ask_cents, asks)."""
    return {
        "aggregatedPrices": [
            {
                "title": title,
                "orderBestPrice": {"Currency": "USD", "Amount": str(bid)},
                "orderCount": str(bids),
                "offerBestPrice": {"Currency": "USD", "Amount": str(ask)},
                "offerCount": str(asks),
            }
            for title, (bid, bids, ask, asks) in titles.items()
        ],
        "nextCursor": "",
    }


def batch_result(
    *done: tuple[str, str], failed: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    """POST /marketplace-api/v2/offers:batchCreate|batchUpdate|batchDelete; done=(offerId, assetId)."""
    return {"offers": [{"id": o, "assetId": a} for o, a in done], "failed": failed or []}


def last_sales(*sales: tuple[str, int, str]) -> dict[str, Any]:
    """GET /trade-aggregator/v1/last-sales; sale=(price in dollars, unix time, Offer|Target)."""
    return {
        "sales": [{"price": p, "date": str(d), "txOperationType": side} for p, d, side in sales]
    }


def customized_fees(default: str = "0.1", **reduced: str) -> dict[str, Any]:
    """GET /exchange/v1/customized-fees; fractions are decimal strings."""
    return {
        "defaultFee": {"fraction": default, "minAmount": 1},
        "reducedFees": [
            {"title": t, "fraction": f, "minPrice": 0, "maxPrice": 100000, "expiresAt": 1796155200}
            for t, f in reduced.items()
        ],
    }


def closed_offers(*trades: dict[str, Any], cursor: str = "") -> dict[str, Any]:
    """GET /marketplace-api/v1/user-offers/closed: PascalCase, Price.Amount in dollars."""
    base = {
        "OfferID": "offer_001",
        "TargetID": "",
        "AssetID": "asset_001",
        "Price": {"Currency": "USD", "Amount": 12.0},
        "Title": "AK-47 | Redline (Field-Tested)",
        "Fee": {"Amount": {"Currency": "USD", "Amount": 0.6}, "Percent": "0.05", "IsPersonal": False},
        "OfferCreatedAt": "1795000000",
        "OfferClosedAt": "1795258947",
        "Status": "successful",
        "FinalizationTime": "1795863747",
    }
    return {"Trades": [{**base, **t} for t in trades], "Total": str(len(trades)), "Cursor": cursor}
