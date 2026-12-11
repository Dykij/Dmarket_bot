"""aggregated-prices asks must cover DMarket-held offers only (includeP2p=False).

Spec v2.0.0 ListAggregatedPricesRequestFilter.includeP2p defaults to true, which mixes
P2P listings into offerBestPrice; the bot buys only type "dmarket" offers. Live check
2026-12-11: with P2P 3 of 5 titles had ask < bid, without P2P none.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.api.dmarket_api_client.market import _MarketMixin
from src.collector import obi_collector as oc


class _Client(_MarketMixin):
    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []

    async def make_request(self, method: str, path: str, params: Any = None, body: Any = None) -> Any:
        self.bodies.append(body)
        return {"aggregatedPrices": [], "nextCursor": ""}


@pytest.mark.asyncio
@pytest.mark.parametrize("titles", [None, ["AK-47 | Redline (Field-Tested)"]])
async def test_bot_requests_exclude_p2p(titles: list[str] | None) -> None:
    client = _Client()
    await client.get_aggregated_prices("a8db", titles)
    assert client.bodies and all(b["filter"]["includeP2p"] is False for b in client.bodies)


def test_collector_excludes_p2p_and_records_it() -> None:
    assert oc.INCLUDE_P2P is False
    assert oc.VERSION == "1.3"
