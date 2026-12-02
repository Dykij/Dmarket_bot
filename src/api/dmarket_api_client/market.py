"""
market.py — Market data endpoints.

Mixin with the read-only market-scan and aggregated-price methods.
Mixed into `DMarketAPIClient` (see `core.py`).
"""

from __future__ import annotations

from typing import Any
from src.utils.units import cents_to_usd

import structlog

logger = structlog.get_logger("DMarketAPI")


class _MarketMixin:
    """Read-only market data endpoints (no writes)."""

    # Declared here so mypy knows the composed class has this method.
    async def make_request(
        self, method: str, path: str,
        params: Any = None, body: Any = None,
    ) -> Any: ...

    async def get_market_items_v2(
        self,
        game_id: str,
        limit: int = 100,
        cursor: str | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        """Marketplace v2 scan using /marketplace-api/v2/offers.

        Returns: {"items": [...], "total": N, "cursor": "..."}
        Supports: gameId, title, limit, cursor, priceFrom, priceTo,
                  orderBy, orderDir, treeFilters.

        Title is passed as-is; signing matches the transmitted URL (core._prepare_request_params).
        """
        params: dict[str, Any] = {"gameId": game_id, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        if filters:
            params.update(filters)
        return await self.make_request(
            "GET", "/marketplace-api/v2/offers", params=params
        )

    # --- v12.0: Aggregated Prices (Strategy A core) ---
    async def get_aggregated_prices(
        self, game_id: str, titles: list[str] | None = None
    ) -> dict[str, dict[str, Any]]:
        """
        Batch fetch of best_bid + best_ask + count for up to 100 items per request.
        Returns: {title: {"best_ask": float, "best_bid": float, "ask_count": int, "bid_count": int}}

        Parses via parse_aggregated_prices_from_dict (Python).
        """
        from src.api.dmarket_parser import parse_aggregated_prices_from_dict

        results: dict[str, dict[str, Any]] = {}

        if not titles:
            try:
                res = await self.make_request(
                    "POST",
                    "/marketplace-api/v1/aggregated-prices",
                    body={"limit": 100, "filter": {"game": game_id}},
                )
                for entry in parse_aggregated_prices_from_dict(res):
                    results[entry["title"]] = {
                        "best_ask": entry["best_ask"],
                        "best_bid": entry["best_bid"],
                        "ask_count": entry["ask_count"],
                        "bid_count": entry["bid_count"],
                    }
            except Exception as e:
                logger.warning(f"Aggregated prices batch failed: {e}", exc_info=True)
            return results

        for chunk_start in range(0, len(titles), 100):
            chunk = titles[chunk_start : chunk_start + 100]
            try:
                res = await self.make_request(
                    "POST",
                    "/marketplace-api/v1/aggregated-prices",
                    body={"limit": 100, "filter": {"game": game_id, "titles": chunk}},
                )
                for entry in parse_aggregated_prices_from_dict(res):
                    results[entry["title"]] = {
                        "best_ask": entry["best_ask"],
                        "best_bid": entry["best_bid"],
                        "ask_count": entry["ask_count"],
                        "bid_count": entry["bid_count"],
                    }
            except Exception as e:
                logger.warning(
                    f"Aggregated prices batch failed (chunk {chunk_start}-{chunk_start+len(chunk)}): {e}",
                    exc_info=True,
                )
                # Do NOT inject zero-filled entries — downstream fee/profit
                # calculators may misinterpret best_ask=0.0 as a free item
                # and attempt wildly incorrect trades.  Items from failed
                # chunks simply won't appear in results, which callers
                # should treat as "price unknown" (skip trade).

        return results

    # --- v12.0: Last Sales (Strategy B) ---
    async def get_last_sales(
        self, game_id: str, title: str, days: int = 30, limit: int = 20
    ) -> list[dict[str, Any]]:
        """
        Fetch real DMarket sale transactions for an item.

        Endpoint: GET /trade-aggregator/v1/last-sales
        Params: gameId, title, limit (<=20 per spec v2.0.0); days is accepted but not sent
        """
        try:
            params = {
                "gameId": game_id,
                "title": title,
                # "days" is not in spec v2.0.0 (gameId, title, limit<=20, offset): not sent
                "limit": min(int(limit), 20),
            }
            res = await self.make_request("GET", "/trade-aggregator/v1/last-sales", params=params)
            sales = res.get("sales", res.get("items", []))
            normalized = []
            for s in sales:
                raw_price = s.get("price", 0)
                try:
                    if isinstance(raw_price, dict):
                        # Legacy {"USD": "<cents>"} shape; not seen in live
                        # responses, kept as cents.
                        price_usd = cents_to_usd(raw_price.get("USD", 0))
                    else:
                        # Live 2026-11-21: decimal USD string ("33.08",
                        # "50.6"), already dollars. Spec v2.0.0 agrees.
                        price_usd = float(raw_price)
                except (ValueError, TypeError):
                    continue
                normalized.append(
                    {
                        "price": price_usd,
                        "date": s.get("date") or s.get("soldAt") or s.get("createdAt"),
                    }
                )
            return normalized
        except Exception as e:
            logger.debug(f"Last sales fetch failed for {title}: {e}")
            return []

    # --- v12.0: Low Fee Items (Strategy C) ---
    async def get_low_fee_items(
        self, game_id: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        """
        Daily list of items with reduced DMarket fees (2-3% vs 5-10%).

        Endpoint: GET /exchange/v1/customized-fees
        """
        try:
            res = await self.make_request(
                "GET",
                "/exchange/v1/customized-fees",
                params={"gameId": game_id, "limit": limit},
            )
            items = (
                res.get("reducedFees", [])
                or res.get("items", [])
                or res.get("customizedFees", [])
            )
            normalized = []
            for it in items:
                title = it.get("title", "")
                fraction = it.get("fraction", "")
                fee = 0.05
                if isinstance(fraction, str):
                    try:
                        # API returns fraction as decimal string, e.g. "0.02".
                        fee = float(fraction)
                    except ValueError:
                        fee = 0.05
                elif isinstance(fraction, (int, float)):
                    fee = float(fraction)
                normalized.append({"title": title, "fee_rate": fee})
            return normalized
        except Exception as e:
            logger.debug(f"Low-fee items fetch failed: {e}")
            return []

    async def get_customized_fees_all(
        self,
        game_id: str,
        page_limit: int = 20,
        max_pages: int = 100,
    ) -> dict[str, Any]:
        """Fetch all pages of GET /exchange/v1/customized-fees using offset pagination."""
        if page_limit <= 0 or max_pages <= 0:
            return {"defaultFee": {}, "reducedFees": []}

        default_fee: dict[str, Any] = {}
        all_reduced: list[dict[str, Any]] = []
        offset = 0

        for _ in range(max_pages):
            res = await self.make_request(
                "GET",
                "/exchange/v1/customized-fees",
                params={"gameId": game_id, "limit": page_limit, "offset": offset},
            )
            if not isinstance(res, dict):
                break
            if not default_fee and isinstance(res.get("defaultFee"), dict):
                default_fee = res["defaultFee"]
            page_items = res.get("reducedFees") or []
            if not page_items:
                break
            all_reduced.extend(page_items)
            if len(page_items) < page_limit:
                break
            offset += page_limit  # f12:page-offset

        return {"defaultFee": default_fee, "reducedFees": all_reduced}

    # --- v17.10: Targets by Title (demand signal) ---
    async def get_targets_by_title(
        self, game_id: str, title: str
    ) -> dict[str, Any]:
        """
        Get buy orders (targets) for a specific item title.

        v17.10: Direct demand signal — shows how many people want to buy
        an item and at what price. More accurate than aggregated bid_count.

        Returns: {"orders": [...], "total_demand": int, "best_bid": float}
        """
        try:
            resp = await self.make_request(
                "GET",
                f"/marketplace-api/v1/targets-by-title/{game_id}/{title}",
            )
            orders = resp.get("orders", [])
            total_demand = sum(int(o.get("amount", 0)) for o in orders)
            best_bid = 0.0
            for o in orders:
                price = int(o.get("price", 0)) / 100.0
                if price > best_bid:
                    best_bid = price
            return {
                "orders": orders,
                "total_demand": total_demand,
                "best_bid": best_bid,
                "order_count": len(orders),
            }
        except Exception as e:
            logger.debug(f"Targets by title failed for {title}: {e}")
            return {"orders": [], "total_demand": 0, "best_bid": 0.0, "order_count": 0}
    async def get_sales_history(self, game: str, title: str, period: str) -> dict[str, Any]:
        """Backward-compatibility wrapper for sources.py"""
        import re
        match = re.search(r'\d+', period)
        days = int(match.group()) if match else 30
        return await self.make_request(
            "GET", 
            "/trade-aggregator/v1/last-sales", 
            params={"gameId": game, "title": title, "days": days, "limit": 20}
        )

    async def get_aggregated_prices_bulk(self, game: str, titles: list[str], limit: int = 1) -> dict[str, Any]:
        """Backward-compatibility wrapper for sources.py"""
        return await self.make_request(
            "POST",
            "/marketplace-api/v1/aggregated-prices",
            body={"limit": limit, "filter": {"game": game, "titles": titles}}
        )
