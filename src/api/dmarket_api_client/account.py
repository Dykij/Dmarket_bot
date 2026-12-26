"""
account.py — Account, balance, inventory, and transaction history.

Mixin with read-only account endpoints. Mixed into `DMarketAPIClient`
(see `core.py`).
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import structlog

from src.api.dmarket_api_client.exceptions import error_brief
from src.config import Config  # P1-20: centralized DRY_RUN
from src.utils import clock
from src.utils.units import cents_to_usd

logger = structlog.get_logger("DMarketAPI")


def _parse_iso_ts(val: Any) -> float:
    """Parse an ISO-8601 timestamp or numeric string/number into Unix seconds (0.0 if unset/epoch)."""
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val) if val > 0 else 0.0
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return 0.0
        try:
            num = float(s)
            return num if num > 0 else 0.0
        except ValueError:
            pass
        try:
            ts = datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
            return ts if ts > 0 else 0.0
        except ValueError:
            return 0.0
    return 0.0


def _dry_run_balance() -> float | None:
    """Paper balance for DRY_RUN, only if the owner set DRY_RUN_BALANCE_FALLBACK; None otherwise."""
    raw = os.getenv("DRY_RUN_BALANCE_FALLBACK")
    return float(raw) if Config.DRY_RUN and raw else None


class _AccountMixin:
    """Read-only account endpoints (balance, inventory, transactions)."""

    # Declared here so mypy knows the composed class has this method.
    async def make_request(
        self, method: str, path: str,
        params: Any = None, body: Any = None,
    ) -> Any: ...

    # v16.3: In-memory balance cache to avoid $1000 fallback on 429
    _cached_balance: float | None = None
    _cached_balance_ts: float = 0.0
    _BALANCE_CACHE_TTL: float = 300.0  # 5 minutes

    # get_real_balance() asks DMarket even in DRY_RUN, so simulated buys and sales do not move it.
    # CycleOrchestrator._cycle_balance adds them; the backtest client moves its own cash.
    BALANCE_IGNORES_SIMULATED_TRADES: bool = True

    # (usd, usdTradeProtected or None) in dollars of the last get_real_balance(); None if it
    # answered from the cache. The backtest client does not declare it.
    last_balance: tuple[float, float | None] | None = None

    async def get_real_balance(self) -> float:
        """USD balance in dollars, asked from DMarket in DRY_RUN too.

        `last_balance` stays None unless DMarket answered. On a failure: the last real balance while
        younger than _BALANCE_CACHE_TTL, then (DRY_RUN only) DRY_RUN_BALANCE_FALLBACK, else raises.
        401/403 always raises: a rejected key must not look like a working account.
        """
        self.last_balance = None
        try:
            res = await self.make_request("GET", "/account/v1/balance")
            if not isinstance(res, dict):
                raise ValueError(f"Unexpected response type from balance API: {type(res)}")
            # Spec components.schemas["representation.UserBalance"] has only usd,
            # usdAvailableToWithdraw, dmc, dmcAvailableToWithdraw (cents as strings);
            # no `balance` field (fetched 2026-12-10 https://docs.dmarket.com/v1/swagger.html).
            # `balance` is kept only as a legacy fallback.
            if "usd" in res:
                usd_balance = cents_to_usd(res["usd"])
            elif "balance" in res:
                usd_balance = float(res["balance"])
            else:
                raise KeyError("Balance fields missing in response")
            if "usdAvailableToWithdraw" in res:
                raw_val = res["usdAvailableToWithdraw"]
                try:
                    withdrawable: Any = cents_to_usd(raw_val)
                    withdrawable_str = f"${withdrawable:.2f}"
                except (ValueError, TypeError):
                    withdrawable = None
                    withdrawable_str = "n/a"
                ratio_str = f"{withdrawable / usd_balance}" if withdrawable is not None and usd_balance else "N/A"
                logger.info(
                    f"OBSERVED (not used): usdAvailableToWithdraw={raw_val} ({withdrawable_str}), "
                    f"usd=${usd_balance:.2f}, ratio={ratio_str}, "
                    # Absent from the spec; shows whether `usd` already excludes held sale money
                    f"usdTradeProtected={res.get('usdTradeProtected', 'absent')}"
                )
            # Update cache on success
            type(self)._cached_balance = usd_balance
            type(self)._cached_balance_ts = clock.monotonic_ts()
            try:
                held = cents_to_usd(res["usdTradeProtected"])
            except (KeyError, TypeError, ValueError):
                held = None  # the field is not in the spec
            self.last_balance = (usd_balance, held)
            return usd_balance
            
        except (KeyError, ValueError, TypeError) as e:
            # Schema parsing error
            cached = type(self)._cached_balance
            cache_age = clock.monotonic_ts() - type(self)._cached_balance_ts
            if cached is not None and cache_age < type(self)._BALANCE_CACHE_TTL:
                logger.error(f"SCHEMA_ERROR: balance fetch parsing failed, using cached ${cached:.2f} (age={cache_age:.0f}s): {error_brief(e)}")
                return cached
            fallback = _dry_run_balance()
            if fallback is not None:
                logger.error(f"SCHEMA_ERROR: balance fetch parsing failed (no cache), using fallback ${fallback:.2f}: {error_brief(e)}")
                return fallback
            raise e
            
        except Exception as e:
            # Network error or other issues
            if getattr(e, "status", None) in (401, 403):
                raise
            cached = type(self)._cached_balance
            cache_age = clock.monotonic_ts() - type(self)._cached_balance_ts
            if cached is not None and cache_age < type(self)._BALANCE_CACHE_TTL:
                logger.warning(f"Balance fetch network failed, using cached ${cached:.2f} (age={cache_age:.0f}s): {error_brief(e)}")
                return cached
            fallback = _dry_run_balance()
            if fallback is not None:
                logger.warning(f"Balance fetch network failed (no cache), using fallback ${fallback:.2f}: {error_brief(e)}")
                return fallback
            raise e

    async def get_user_inventory(
        self, game_id: str, limit: int = 50, cursor: str | None = None
    ) -> dict[str, Any]:
        """Fetch the user's inventory (one page).

        Endpoint: GET /marketplace-api/v2/user/inventory (spec v2.0.0:
        gameId + limit 1..100 required, cursor optional). The old
        /exchange/v1/user-inventory is absent from the spec and answered 404
        on the live read of 2026-11-15.

        Returns the legacy shape {"objects": [...], "cursor": str | None} that
        callers already use. Each object carries itemId/assetId (both =
        attributes.id), title, inGameAssetId and inMarket (item-level flag:
        True = held on DMarket, False = still in the Steam inventory, None =
        not present in the response). It is NOT verified whether items already
        listed for sale appear here. Errors are not swallowed.
        """
        params: dict[str, Any] = {"gameId": game_id, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        res = await self.make_request(
            "GET", "/marketplace-api/v2/user/inventory", params=params
        )
        objects: list[dict[str, Any]] = []
        for it in (res or {}).get("items") or []:
            attrs = it.get("attributes") or {}
            asset_id = attrs.get("id", "")
            objects.append(
                {
                    "itemId": asset_id,
                    "assetId": asset_id,
                    "title": attrs.get("title", ""),
                    "inGameAssetId": attrs.get("inGameAssetId", ""),
                    "inMarket": it.get("inMarket"),
                }
            )
        return {"objects": objects, "cursor": (res or {}).get("cursor") or None}

    # --- v12.2: Detailed Inventory with Status (Phase 2.1) ---
    # Confirmed: dmarket.com/blog/dmarket-public-api-updates/, 2026-03-24 — status values trade_protected/reverted, FinalizationTime field.
    async def get_user_inventory_detailed(
        self,
        game_id: str,
        limit: int = 100,
        cursor: str | None = None,
        basic: bool = False,
    ) -> list[dict[str, Any]] | None:
        """
        Fetch user inventory with FULL status info: trade_protected, reverted, FinalizationTime.

        Endpoint: GET /marketplace-api/v2/user/inventory (spec v2.0.0: gameId + limit 1..100, cursor).
        `basic` is kept in the signature for call compatibility and is not sent to v2.

        Returns the WHOLE inventory ([] = read and empty) or None: the caller marks every item missing
        from the answer as phantom, so a partial list (a failed page, more than 10 pages) would lose
        real items.
        """
        del basic  # unused in v2
        all_items: list[dict[str, Any]] = []
        current_cursor = cursor or ""
        seen_cursors: set[str] = set()

        for _ in range(10):  # max 10 pages = 1000 items
            params: dict[str, Any] = {"gameId": game_id, "limit": limit}
            if current_cursor:
                params["cursor"] = current_cursor
            try:
                res = await self.make_request("GET", "/marketplace-api/v2/user/inventory", params=params)  # sel5:v2-path
            except Exception as e:
                logger.warning(f"Detailed inventory fetch failed: {error_brief(e)}")
                return None

            now = clock.now_ts()
            items = (res or {}).get("items", (res or {}).get("objects"))
            if not isinstance(items, list):
                logger.warning("Detailed inventory: the answer has no list of items, status sync skipped")
                return None
            for it in items:
                attrs = it.get("attributes") or {}
                item_id = attrs.get("id", "")  # sel5:map-item-id
                title = attrs.get("title", "")  # sel5:map-title

                unlock_ts = _parse_iso_ts(attrs.get("unlockDate"))
                revert_ts = _parse_iso_ts(attrs.get("revertPendingUntil"))
                finalization_time = max(unlock_ts, revert_ts)

                raw_status = str(attrs.get("status") or it.get("status") or "").strip().lower()
                is_locked = revert_ts > now or unlock_ts > now  # sel6:is-locked
                if raw_status in ("reverted", "sold", "trade_protected"):
                    status_lower = raw_status
                elif is_locked:
                    status_lower = "trade_protected"
                else:
                    status_lower = "active"

                created_at = _parse_iso_ts(it.get("createdAt") or it.get("acquiredAt"))

                all_items.append(
                    {
                        "itemId": item_id,
                        "title": title,
                        "status": status_lower,
                        "FinalizationTime": finalization_time,
                        "createdAt": created_at,
                    }
                )

            if current_cursor:
                seen_cursors.add(current_cursor)
            current_cursor = (res or {}).get("cursor") or ""  # sel5:cursor-next
            if not current_cursor or current_cursor in seen_cursors:
                return all_items

        logger.warning(f"Detailed inventory is longer than {len(all_items)} items, status sync skipped")
        return None

