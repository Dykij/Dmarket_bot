"""A best bid above the best ask: find the bid that an ordinary copy of the item can be sold to."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("SnipingBot")


async def correct_crossed_bids(client: Any, game_id: str, prices: dict[str, Any]) -> None:
    """Change `best_bid` in place where it is above `best_ask`.

    DMarket fills a buy order as soon as an offer fits it, so a bid that stays above the cheapest
    offer usually wants something the offer does not have: one float range, pattern or phase.
    The bot took such a bid for the price of any copy, and it is the only reason it buys for.
    `bid_known` = False: the buy orders were not read, and the ask set instead is no price to sell at.
    """
    for title, data in (prices or {}).items():
        bid, ask = data.get("best_bid") or 0.0, data.get("best_ask") or 0.0
        if not 0 < ask < bid:
            continue
        ordinary = await client.get_ordinary_bid(game_id, title)
        # Unknown: count no more than the ask, so that nothing is bought because of this bid
        data["best_bid"] = min(bid, ask if ordinary is None else ordinary)
        if ordinary is None:
            data["bid_known"] = False
        if data["best_bid"] < bid:
            found = "unknown" if ordinary is None else f"${ordinary:.2f}"
            logger.info(f"[PRICES] {title}: best bid ${bid:.2f} is not for any copy, ordinary bid: {found}")
