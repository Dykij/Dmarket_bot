"""
buy_orders.py — Which buy orders of a title accept any copy of it.

Reads the answer of GET /marketplace-api/v1/targets-by-title/{game_id}/{title}. The spec says only
that `attributes` holds "quality/rarity/skin parameters, depending on the game", so the names come
from the other target endpoints: create (`floatPartValue`, `phase`, `paintSeed`), the list of own
targets (a nested `cs2` with `floatPart`, `phase`, `paintSeed`, `isAdvanced`) and last-sales
(`orderAttributes.isAdvanced`). A name that is not known counts as a demand: a missed buy costs
nothing, a buy because of an order that does not take the item does.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import structlog

from src.utils.units import cents_to_usd

logger = structlog.get_logger("DMarketAPI")

# They narrow the order down to some copies of the title
_DEMANDS = frozenset({
    "floatpartvalue", "floatpart", "paintseed", "phase", "phasetitle", "isadvanced", "rareinfo",
    "rarepattern",
})
# The same for every copy of the title: they describe it
_DESCRIBES_TITLE = frozenset({
    "title", "name", "image", "imageuri", "slug", "itemslug", "gameid", "category", "categorypath",
    "exterior", "quality", "rarity", "collection", "family", "type", "itemtype", "namecolor",
    "backgroundcolor",
})
_NOT_SET = frozenset({"", "0", "any", "none", "null", "false", "[]"})


def _set_attributes(attributes: dict[str, Any]) -> Iterator[str]:
    """Names of the attributes with a value, lower case, also of nested groups such as `cs2`."""
    for name, value in attributes.items():
        if isinstance(value, dict):
            yield from _set_attributes(value)
            continue
        text = str(value).strip().lower()
        if text not in _NOT_SET and not text.endswith("unspecified"):
            yield str(name).lower()


def accepts_any_copy(order: dict[str, Any]) -> bool:
    """True if the order sets no float range, pattern, phase or anything else we do not know."""
    demands = set(_set_attributes(order.get("attributes") or {})) - _DESCRIBES_TITLE
    unknown = demands - _DEMANDS
    if unknown:
        logger.warning(f"Buy order with unknown attributes {sorted(unknown)}: counted as a special one")
    return not demands


def best_ordinary_bid(orders: list[dict[str, Any]], title: str) -> float:
    """Best price in USD among the orders that any copy of `title` fits; 0.0 if there is none.

    Raises ValueError for orders of another item: a title encoded twice in the path is answered
    with 200 and the orders of somebody else (project notes on signing, 2026-11-25).
    """
    others = {o.get("title") for o in orders} - {title}
    if others:
        raise ValueError(f"answer is about another item: {sorted(map(str, others))[:3]}")
    return max((cents_to_usd(o["price"]) for o in orders if accepts_any_copy(o)), default=0.0)
