"""The bot sees, buys and lists DMarket-held offers only: the owner does not trade P2P.

Spec v2.0.0 ListAggregatedPricesRequestFilter.includeP2p defaults to true, which mixes
P2P listings into offerBestPrice; the bot buys only type "dmarket" offers. Live check
2026-12-11: with P2P 3 of 5 titles had ask < bid, without P2P none.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.api.dmarket_api_client.market import _MarketMixin
from src.collector import obi_collector as oc
from src.core.target_sniping.item_utils import can_buy_and_resell, usable_offers


class _Client(_MarketMixin):
    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.params: list[dict[str, Any]] = []

    async def make_request(self, method: str, path: str, params: Any = None, body: Any = None) -> Any:
        self.bodies.append(body)
        self.params.append(params)
        return {"aggregatedPrices": [], "nextCursor": ""}


@pytest.mark.asyncio
@pytest.mark.parametrize("filters", [{}, {"title": "Kilowatt Case"}, {"offerType": "all"}])
async def test_offers_scan_requests_dmarket_offers_only(filters: dict[str, Any]) -> None:
    """GET /marketplace-api/v2/offers: offerType dmarket|p2p|all (spec v2.0.0), sent explicitly."""
    client = _Client()
    await client.get_market_items_v2("a8db", limit=5, cursor="c1", **filters)
    assert client.params[-1]["offerType"] == "dmarket"
    assert client.params[-1]["cursor"] == "c1"


@pytest.mark.asyncio
@pytest.mark.parametrize("titles", [None, ["AK-47 | Redline (Field-Tested)"]])
async def test_bot_requests_exclude_p2p(titles: list[str] | None) -> None:
    client = _Client()
    await client.get_aggregated_prices("a8db", titles)
    assert client.bodies and all(b["filter"]["includeP2p"] is False for b in client.bodies)


def test_collector_excludes_p2p_and_records_it() -> None:
    assert oc.INCLUDE_P2P is False
    assert oc.VERSION == "1.3"


def test_a_p2p_offer_is_never_usable() -> None:
    offers = [{"title": "T", "offerId": kind, "offerType": kind} for kind in ("p2p", "dmarket")]
    assert [o["offerId"] for o in usable_offers({"items": offers}, "T")] == ["dmarket"]
    assert can_buy_and_resell({"title": "T"})  # an answer without the field is not refused


def test_no_p2p_endpoint_in_the_source() -> None:
    sources = list((Path(__file__).parents[2] / "src").rglob("*.py"))
    assert sources
    assert [p for p in sources if "/p2p" in p.read_text(encoding="utf-8")] == []
