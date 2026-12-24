"""
user_targets.py — Own buy orders (targets): list, history, create, delete.

Written from spec v2.0.0 (read 2026-12-24), never called live. The trading loop does not use it:
buying with own targets is a hypothesis that waits for the backtest (backtest/maker_scheme.py).
With DRY_RUN=true create and delete are only simulated, like every other write.

The units differ by endpoint: create and the history use dollars, the list uses cents.

Rules of DMarket outside the spec (help pages and blog, read 2026-12-24): a target is switched off
when the balance is lower than its price and removed after 7 days of being off; money from Instant
Sell or a trade cannot pay for targets; stickers cannot be asked for.
"""

from __future__ import annotations

from typing import Any

from src.utils.units import cents_to_usd, usd_to_cents

MAX_TARGETS_PER_REQUEST = 100
MAX_AMOUNT = 100  # items in one target


class _UserTargetsMixin:
    """Own targets. Mixed into `DMarketAPIClient` (see `core.py`)."""

    # Declared here so mypy knows the composed class has this method.
    async def make_request(
        self, method: str, path: str,
        params: Any = None, body: Any = None,
    ) -> Any: ...

    async def get_user_targets(
        self, game_id: str, limit: int = 100, cursor: str | None = None, title: str | None = None
    ) -> dict[str, Any]:
        """One page of own targets, active and inactive: {"objects": [...], "cursor": str | None}."""
        params: dict[str, Any] = {"gameId": game_id, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        if title:
            params["title"] = title
        res = await self.make_request("GET", "/marketplace-api/v2/user/targets", params=params)
        objects = [
            {
                "targetId": t["targetId"],
                "title": t.get("title", ""),
                "amount": int(t.get("amount") or 0),
                "active": t.get("status") == "TARGET_STATUS_ACTIVE",
                "price_usd": cents_to_usd(t["priceCents"]),
                "attributes": t.get("attributes") or {},
            }
            for t in res.get("items") or []
        ]
        return {"objects": objects, "cursor": res.get("cursor") or None}

    async def get_user_closed_targets(
        self, limit: int = 100, cursor: str | None = None
    ) -> dict[str, Any]:
        """Purchases made by own targets, newest first: {"objects": [...], "cursor": str | None}.

        `status` is successful, reverted (the seller took the item back) or trade_protected.
        """
        params: dict[str, Any] = {"Limit": str(limit), "OrderDir": "desc"}
        if cursor:
            params["Cursor"] = cursor
        res = await self.make_request("GET", "/marketplace-api/v1/user-targets/closed", params=params)
        objects = [
            {
                "targetId": t.get("TargetID", ""),
                "assetId": t.get("AssetID", ""),
                "title": t.get("Title", ""),
                "status": str(t.get("Status", "")).lower(),
                "price_usd": float(t["Price"]["Amount"]),
                "closed_at": float(t.get("ClosedAt") or 0),
                "finalization_time": float(t.get("FinalizationTime") or 0),
            }
            for t in res.get("Trades") or []
        ]
        return {"objects": objects, "cursor": res.get("Cursor") or None}

    async def create_targets(self, game_id: str, targets: list[dict[str, Any]]) -> dict[str, Any]:
        """Place targets: [{"title": str, "price_usd": float, "amount": int = 1, "attrs": dict = {}}].

        `attrs` may set floatPartValue ("FT-0"), phase ("ruby") and paintSeed (int); without it the
        target takes any copy. The answer has one entry in "Result" per target with Successful and
        TargetID or Error: one refused target does not fail the others. The API has no idempotency
        key: after a timeout read get_user_targets before trying again.
        """
        if not 0 < len(targets) <= MAX_TARGETS_PER_REQUEST:
            raise ValueError(f"{len(targets)} targets in a request, allowed 1..{MAX_TARGETS_PER_REQUEST}")
        entries = []
        for target in targets:
            amount, cents = int(target.get("amount", 1)), usd_to_cents(target["price_usd"])
            if not 0 < amount <= MAX_AMOUNT or cents <= 0:
                raise ValueError(f"Target {target['title']}: amount {amount}, price {cents} cents")
            entry: dict[str, Any] = {
                "Amount": str(amount),
                "Price": {"Currency": "USD", "Amount": cents_to_usd(cents)},
                "Title": target["title"],
            }
            if target.get("attrs"):
                entry["Attrs"] = target["attrs"]
            entries.append(entry)
        return await self.make_request(
            "POST", "/marketplace-api/v1/user-targets/create",
            body={"GameID": game_id, "Targets": entries},
        )

    async def delete_targets(self, target_ids: list[str]) -> dict[str, Any]:
        """Remove own targets; "Result" says for each one whether it was removed."""
        return await self.make_request(
            "POST", "/marketplace-api/v1/user-targets/delete",
            body={"Targets": [{"TargetID": target_id} for target_id in target_ids]},
        )
