"""Pure parser and lookup for DMarket /exchange/v1/customized-fees schedule."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReducedFee:
    """Single reduced-fee entry for a market title."""

    fraction: float
    min_price: int
    max_price: int
    expires_at: int


@dataclass
class FeeSchedule:
    """Parsed customized-fees schedule (default + per-title reduced tiers)."""

    default_fraction: float
    min_amount: int
    reduced: dict[str, list[ReducedFee]]

    def fee_fraction(self, title: str, price_cents: int, now: int) -> float:
        """Return applicable fee fraction for title at price_cents and unix time now.

        If multiple reduced entries match, picks the lowest fraction (assumption:
        the OpenAPI spec does not document tie-breaking for overlapping entries).
        """
        entries = self.reduced.get(title, [])
        matching: list[ReducedFee] = []
        for rf in entries:
            in_range = rf.min_price <= price_cents <= rf.max_price  # f12:range-check
            not_expired = now < rf.expires_at  # f12:expiry-check
            if in_range and not_expired:
                matching.append(rf)
        if not matching:
            fraction = self.default_fraction  # f12:default-fee
            return fraction
        best = min(matching, key=lambda r: r.fraction)
        fraction = best.fraction  # f12:reduced-pick
        return fraction


def parse_customized_fees(resp: dict[str, Any]) -> FeeSchedule:
    """Parse raw GET /exchange/v1/customized-fees JSON into a FeeSchedule."""
    default_raw = resp.get("defaultFee") or {}
    if not isinstance(default_raw, dict):
        default_raw = {}  # junk default: fraction 0 falls back to the unknown rate
    default_fraction = float(default_raw.get("fraction", 0.0))
    min_amount = int(default_raw.get("minAmount", 0))

    reduced: dict[str, list[ReducedFee]] = {}
    for item in resp.get("reducedFees") or []:
        if not isinstance(item, dict):
            continue  # a junk entry costs that title its reduced fee, not the whole schedule
        title = item.get("title")
        if not title:
            continue
        try:
            entry = ReducedFee(
                fraction=float(item["fraction"]),
                min_price=int(item["minPrice"]),
                max_price=int(item["maxPrice"]),
                expires_at=int(item["expiresAt"]),
            )
        except (KeyError, TypeError, ValueError):
            continue  # unreadable entry: the title pays the default fee
        if not 0 < entry.fraction < 1:
            continue
        reduced.setdefault(title, []).append(entry)

    return FeeSchedule(
        default_fraction=default_fraction,
        min_amount=min_amount,
        reduced=reduced,
    )
