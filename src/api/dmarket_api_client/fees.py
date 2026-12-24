"""
fees.py — DMarket sell fees (GET /exchange/v1/customized-fees).

Mixin with the fee endpoint. Mixed into `DMarketAPIClient` (see `core.py`).
Decisions read the fee through `src/utils/fee_utils.py`, not from here.

`offerType` is sent explicitly although "dmarket" is the default (spec v2.0.0): other offer
types have fees of their own.
"""

from __future__ import annotations

from typing import Any

import structlog

logger = structlog.get_logger("DMarketAPI")


class _FeesMixin:
    """Read-only fee endpoint (no writes)."""

    async def make_request(
        self, method: str, path: str,
        params: Any = None, body: Any = None,
    ) -> Any: ...

    async def get_low_fee_items(
        self, game_id: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        """First page of the daily reduced-fee list: titles for the low-fee scan."""
        try:
            res = await self.make_request(
                "GET",
                "/exchange/v1/customized-fees",
                params={"gameId": game_id, "offerType": "dmarket", "limit": limit},
            )
            normalized = []
            for it in res.get("reducedFees") or []:
                try:
                    fee = float(it["fraction"])  # decimal string, e.g. "0.02"
                except (KeyError, TypeError, ValueError):
                    continue
                normalized.append({"title": it.get("title", ""), "fee_rate": fee})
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
                params={
                    "gameId": game_id, "offerType": "dmarket", "limit": page_limit, "offset": offset,
                },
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
