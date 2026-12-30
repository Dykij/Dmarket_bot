"""item_utils.py — Shared helpers for DMarket item dict normalization.

DMarket API V1 uses top-level 'title', V2 nests it under 'attributes'.
This module provides a single extraction point to avoid scattered fallbacks.
"""

from __future__ import annotations

from typing import Any


def get_item_title(item: dict[str, Any]) -> str:
    """Extract item title from V1 or V2 DMarket API format.

    V1: {"title": "AK-47 | Redline"}
    V2: {"attributes": [{"key": "title", "value": "AK-47 | Redline"}]}
    V2 flat (some endpoints): {"attributes": {"title": "AK-47 | Redline"}}
    """
    title = item.get("title", "")
    if title:
        return title
    attrs = item.get("attributes")
    if isinstance(attrs, dict):
        return attrs.get("title", "")
    if isinstance(attrs, list):
        for attr in attrs:
            if isinstance(attr, dict) and attr.get("key") == "title":
                return attr.get("value", "")
    return ""


def can_buy_and_resell(offer: dict[str, Any]) -> bool:
    """False for an offer that cannot be bought now or whose item cannot be listed later.

    Spec v2.0.0 (marketplacev2OfferV2): `locked` — "cannot be bought"; attributes
    `saleRestricted`, `overstocked`, `sellUnavailable` — the item or title cannot be sold.
    `offerType` "p2p" is refused too: the owner does not trade P2P.
    """
    attrs = offer.get("attributes")
    flags = attrs if isinstance(attrs, dict) else {}
    return not (
        offer.get("locked")
        or offer.get("offerType") == "p2p"
        or flags.get("saleRestricted")
        or flags.get("overstocked")
        or flags.get("sellUnavailable")
    )


def usable_offers(page: dict[str, Any], title: str) -> list[dict[str, Any]]:
    """Offers of a market page that are exactly `title` (the API matches a prefix) and tradable."""
    offers = page.get("items") or page.get("objects") or []
    return [o for o in offers if get_item_title(o) == title and can_buy_and_resell(o)]


def get_offer_attr_id(item: dict[str, Any]) -> str:
    """attributes.id of a market offer (the id the bought item is expected to keep), or "".

    Only the flat dict form of V2 offers is read; anything else gives "" and the buy is linked
    by title later, as before.
    """
    attrs = item.get("attributes")
    if isinstance(attrs, dict):
        return str(attrs.get("id") or "")
    return ""


def get_rarity_attributes(item: dict[str, Any]) -> dict[str, Any]:
    """Float, pattern, phase, fade and stickers of an item, from the V1 or V2 format.

    V2 (spec v2.0.0, `assetCS2Attributes`) nests them under attributes.cs2; V1 is a list of
    {"name", "value"}. The result uses one set of names: floatPartValue, paintSeed, phase
    ("Ruby", "Phase 2"), fadePercent, stickers (names without the "Sticker | " prefix).
    """
    raw = item.get("attributes")
    cs2 = raw.get("cs2") if isinstance(raw, dict) else None
    if isinstance(cs2, dict):
        attrs: dict[str, Any] = {
            "floatPartValue": cs2.get("float") or "",
            "paintSeed": cs2.get("paintSeed") or 0,
            "phase": cs2.get("phase") or "",
            "fadePercent": cs2.get("fadePercent") or "0",
            "stickers": cs2.get("stickers") or [],
        }
    elif isinstance(raw, list):
        attrs = {
            str(a.get("key") or a.get("name")): a.get("value", "") for a in raw if isinstance(a, dict)
        }
    else:
        attrs = dict(raw) if isinstance(raw, dict) else {}
    attrs["phase"] = str(attrs.get("phase") or "").replace("-", " ").title()
    attrs["stickers"] = [
        {**s, "name": str(s.get("name") or "").removeprefix("Sticker | ")}
        for s in (attrs.get("stickers") or item.get("stickers") or [])
        if isinstance(s, dict)
    ]
    return attrs


def get_skin_family(title: str) -> str:
    """Skin name without weapon and wear: "★ Karambit | Doppler (Factory New)" -> "Doppler"."""
    _weapon, _sep, skin = title.partition(" | ")
    return skin.rsplit(" (", 1)[0].strip()
