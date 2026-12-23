"""
targets.py — Instant purchase (offers-buy).

Target (buy order) methods were removed 2026-12-02: unused and not
matching spec v2.0.0. Mixed into `DMarketAPIClient` (see `core.py`).
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


class _TargetsMixin:
    """Instant purchase of market offers (PATCH /exchange/v1/offers-buy)."""

    _cached_balance: float | None  # set by _AccountMixin

    # Declared here so mypy knows the composed class has this method.
    async def make_request(
        self, method: str, path: str,
        params: Any = None, body: Any = None,
    ) -> Any: ...

    # --- Trading Ops (instant buy) ---
    async def buy_items(self, offers: list[dict[str, Any]]) -> dict[str, Any]:
        """
        Instant Purchase of existing market listings.
        Payload: [{"offerId": "...", "price": {"amount": "123", "currency": "USD"}}]
        Endpoint: PATCH /exchange/v1/offers-buy (verified 2026-06-06, was 404 on
        /exchange/v1/market/buy)
        NOTE: Kept on v1 as v2 does not exist for this functionality.

        Body per spec v2.0.0 (entity.OfferPrice): offerId, price{amount (cents,
        string), currency}, type. `type` defaults to "dmarket" here (a P2P
        offer sent as dmarket fails; pass type="p2p" explicitly and buy P2P in
        a request of its own). `clientOrderId` is NOT sent: it appears nowhere
        in the spec and the server's reaction is unverified. A repeated buy of
        the same offerId cannot succeed twice (the offer is gone), so a retry
        after a timeout may report a failure for a purchase that went through;
        the inventory sync (`_sync_real_inventory`) picks such items up.
        """
        enriched = []
        for o in offers:
            o_copy = dict(o)
            o_copy.pop("clientOrderId", None)
            o_copy.setdefault("type", "dmarket")
            enriched.append(o_copy)
        try:
            return await self.make_request(
                "PATCH", "/exchange/v1/offers-buy", body={"offers": enriched}
            )
        finally:
            # The balance read before the buy is wrong now, also when the answer was lost: old
            # cash plus the new item looked like a profit, then like a drawdown that stops buying
            type(self)._cached_balance = None
