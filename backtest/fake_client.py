"""Strict offline DMarket API client for backtest v2."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.api.dmarket_api_client.fees import _FeesMixin


@dataclass(frozen=True)
class TickQuote:
    """Single valid market quote for one title on one tick."""

    title: str
    best_ask: float
    best_bid: float
    ask_count: int
    bid_count: int
    offer_id: str
    created_at: int


class FakeDMarketClient(_FeesMixin):
    """Strict offline DMarket client implementing only spec §3 + real _FeesMixin."""

    default_fee = "0.1"  # `defaultFee` of the live read on 2026-11-28

    def __init__(
        self,
        balance_provider: Callable[[], float],
        warmup_end_ts: int = 1792673400,
        *,
        buy_inverted: bool = True,
        sales_index: Any = None,
        fees_timeline: Any = None,
    ) -> None:
        self._buy_inverted = buy_inverted
        # Collected data (backtest/collected_data.py). None keeps the old behaviour: no sales, default fee.
        self._sales_index = sales_index
        self._fees_timeline = fees_timeline
        self._balance_provider = balance_provider
        self._warmup_end_ts = warmup_end_ts

        self._tick_ts: int = 0
        self._quotes: dict[str, TickQuote] = {}

        self.call_counts: dict[str, int] = {}
        self.unknown_calls: list[str] = []
        self.network_attempts: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def set_tick(self, tick_ts: int, quotes: dict[str, TickQuote]) -> None:
        """Update current tick timestamp and valid quotes."""
        self._tick_ts = tick_ts
        self._quotes = quotes

    def _record_call(self, name: str) -> None:
        self.call_counts[name] = self.call_counts.get(name, 0) + 1

    async def make_request(
        self,
        method: str,
        path: str,
        params: Any = None,
        body: Any = None,
    ) -> Any:
        """Forbid any network request and record the attempt."""
        self.network_attempts.append((f"{method} {path}", (params,), {"body": body}))
        raise RuntimeError(f"Network request forbidden in backtest: {method} {path}")

    async def get_real_balance(self) -> float:
        self._record_call("get_real_balance")
        return float(self._balance_provider())

    async def get_aggregated_prices(
        self,
        game_id: str,
        titles: list[str] | None = None,
    ) -> dict[str, dict[str, Any]]:
        self._record_call("get_aggregated_prices")
        target_titles = list(self._quotes.keys()) if titles is None else titles
        result: dict[str, dict[str, Any]] = {}
        for title in target_titles:
            q = self._quotes.get(title)
            if q is None:
                continue
            result[title] = {
                "best_ask": q.best_ask,
                "best_bid": q.best_bid,
                "ask_count": q.ask_count,
                "bid_count": q.bid_count,
            }
        return result

    async def get_ordinary_bid(self, game_id: str, title: str) -> float | None:
        """The collected data does not say which buy orders want a special float or pattern: every bid counts."""
        self._record_call("get_ordinary_bid")
        q = self._quotes.get(title)
        return q.best_bid if q is not None else None

    async def get_market_items_v2(
        self,
        game_id: str,
        limit: int = 100,
        cursor: str | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        self._record_call("get_market_items_v2")
        # Only the wrapper mirrors spec v2.0.0 marketplacev2GetMarketplaceOffersResponse
        # {items, total, cursor} (docs.dmarket.com/v1/swagger.html, fetched 2026-12-10).
        # Item fields do not: spec items (marketplacev2OfferV2) carry offerId, priceCents
        # as a string, createdAt as date-time; title, itemId and price.USD are not in the
        # schema and stay here because the bot's readers fall back to them.
        if self._tick_ts < self._warmup_end_ts:
            return {"items": [], "total": 0, "cursor": ""}
        if filters.get("treeFilters") or cursor:
            return {"items": [], "total": 0, "cursor": ""}

        req_title = filters.get("title")
        price_from = int(filters["priceFrom"]) if filters.get("priceFrom") is not None else None
        price_to = int(filters["priceTo"]) if filters.get("priceTo") is not None else None

        matched: list[dict[str, Any]] = []
        candidates = (
            [self._quotes[req_title]] if req_title is not None and req_title in self._quotes else
            ([] if req_title is not None else list(self._quotes.values()))
        )
        for q in candidates:
            # O3b (2026-12-11): inverted tick = P2P ask in pre-1.3 data (includeP2p default true;
            # live check logs/api/20261211-132022_aggregated-prices.json); the bot buys DMarket
            # offers only, so no offer is listed
            if not self._buy_inverted and q.best_ask < q.best_bid:
                continue
            price_cents = int(round(q.best_ask * 100))
            if price_from is not None and price_cents < price_from:
                continue
            if price_to is not None and price_cents > price_to:
                continue
            matched.append({
                "title": q.title,
                "offerId": q.offer_id,
                "itemId": q.offer_id,
                "priceCents": price_cents,
                "price": {"USD": str(price_cents)},
                "createdAt": q.created_at,
            })

        matched.sort(key=lambda obj: (obj["priceCents"], obj["title"]))
        return {
            "items": matched[:limit],
            "total": len(matched),
            "cursor": "",
        }

    async def buy_items(self, offers: list[dict[str, Any]]) -> dict[str, Any]:
        self._record_call("buy_items")
        if self._tick_ts < self._warmup_end_ts:
            return {
                "status": "TxFailed",
                "dmOffersStatus": {
                    str(o.get("offerId", "")): {"success": False} for o in offers
                },
            }
        return {
            "status": "TxSuccess",
            "dmOffersStatus": {
                str(o.get("offerId", "")): {"success": True} for o in offers
            },
        }

    async def get_last_sales(
        self, game_id: str, title: str, days: int = 30, limit: int = 20
    ) -> list[dict[str, Any]]:
        self._record_call("get_last_sales")
        if self._sales_index is None:
            return []
        # Only sales a bot could see at the current tick (see collected_data.py).
        return self._sales_index.sales_for(title, at=self._tick_ts, days=days, limit=min(int(limit), 20))

    async def get_low_fee_items(self, *args: Any, **kwargs: Any) -> list[Any]:
        self._record_call("get_low_fee_items")
        return []

    async def get_customized_fees_all(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Without collected fees every title pays the default fee; with them, the latest schedule known at the tick."""
        self._record_call("get_customized_fees_all")
        if self._fees_timeline is not None:
            known = self._fees_timeline.at(self._tick_ts)
            # Nothing known yet: an answer without defaultFee makes the bot use its unknown-fee rate.
            return known if known is not None else {"defaultFee": {}, "reducedFees": []}
        return {"defaultFee": {"minAmount": 1, "fraction": self.default_fee}, "reducedFees": []}

    def __getattr__(self, name: str) -> Any:
        self.unknown_calls.append(name)
        raise AttributeError(f"FakeDMarketClient has no attribute {name!r}")
