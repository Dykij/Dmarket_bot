"""
fees.py — DMarket sell fees (GET /exchange/v1/customized-fees).

Mixin with the fee endpoint. Mixed into `DMarketAPIClient` (see `core.py`).
Decisions read the fee through `src/utils/fee_utils.py`, not from here.

`offerType` is sent explicitly although "dmarket" is the default (spec v2.0.0): other offer
types have fees of their own.
"""

from __future__ import annotations

import asyncio
from typing import Any

import structlog

from src.api.dmarket_api_client.exceptions import error_brief
from src.utils import clock

logger = structlog.get_logger("DMarketAPI")


class FeePageError(ValueError):
    """The answer is not a page of the customized-fees list."""


def _reduced_fees(page: Any) -> list[Any]:
    """`reducedFees` of one page, empty after the last title. Raises FeePageError for any other answer."""
    if not isinstance(page, dict) or not page.get("defaultFee") or not isinstance(page["defaultFee"], dict):
        raise FeePageError("customized-fees answer has no defaultFee")
    items = page.get("reducedFees")
    if items is None:
        return []
    if not isinstance(items, list):
        raise FeePageError("customized-fees answer: reducedFees is not a list")
    return items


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
        page_limit: int = 100,
        max_pages: int = 1000,
        time_budget_s: float = 90.0,
    ) -> dict[str, Any]:
        """Fetch all pages of GET /exchange/v1/customized-fees using offset pagination.

        `complete` in the answer is True only when the list was read to its end. A failed page, the end
        of `time_budget_s` or of `max_pages` stops the reading: the titles read so far are returned with
        `complete` False and a warning is logged. A failure of the first page raises: nothing is read yet.
        The budget covers the requests too; keep it below the timeout of the caller (fee_utils.py), which
        drops the whole list.
        """
        if page_limit <= 0 or max_pages <= 0:
            return {"defaultFee": {}, "reducedFees": [], "complete": False}

        default_fee: dict[str, Any] = {}
        all_reduced: list[dict[str, Any]] = []
        offset = 0
        stop_reason = ""
        started_s = clock.monotonic_ts()

        for page in range(max_pages):
            left_s = time_budget_s - (clock.monotonic_ts() - started_s)
            if page and left_s <= 0:
                stop_reason = f"time budget of {time_budget_s:.0f} s spent"
                break
            try:
                res = await asyncio.wait_for(
                    self.make_request(
                        "GET",
                        "/exchange/v1/customized-fees",
                        params={
                            "gameId": game_id, "offerType": "dmarket", "limit": page_limit, "offset": offset,
                        },
                    ),
                    timeout=left_s,
                )
                page_items = _reduced_fees(res)
            except Exception as e:
                if not page:
                    raise
                stop_reason = f"page at offset {offset} failed ({error_brief(e)})"
                break
            if not page:
                default_fee = res["defaultFee"]
            all_reduced.extend(page_items)
            if len(page_items) < page_limit:
                break
            offset += page_limit  # f12:page-offset
        else:
            stop_reason = f"max_pages={max_pages} reached"

        if stop_reason:
            logger.warning(f"[FEES] customized-fees is incomplete: {len(all_reduced)} titles read, {stop_reason}")
        return {"defaultFee": default_fee, "reducedFees": all_reduced, "complete": not stop_reason}
