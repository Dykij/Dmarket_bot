"""
inventory.py — v12.2 inventory status sync (trade_protected, reverted).

Mixin with the inventory-status helpers. Mixed into `SnipingLoop`
(see `core.py`).
"""

from __future__ import annotations
from src.core.target_sniping.item_utils import get_item_title

from src.config import Config  # P1-20: centralized DRY_RUN
import logging
from typing import Any

from src.db.price_history import price_db
from src.utils import clock

logger = logging.getLogger("SnipingBot")

# An empty inventory writes every open row off, so one such answer is not enough
_EMPTY_ANSWERS = 3


class _InventoryMixin:
    """v12.2 inventory status sync (trade_protected, reverted)."""

    # These attributes are set on the instance by SnipingLoop.__init__
    client: Any  # DMarketAPIClient
    risk: Any
    _empty_answers: int = 0  # empty inventories in a row
    _sync_failing: bool = False  # the failure is already in the log

    # ------------------------------------------------------------------
    # v12.2 Phase 2.1: Inventory Status Sync (trade_protected, reverted)
    # ------------------------------------------------------------------
    async def _sync_inventory_statuses(self, game_id: str) -> None:
        """
        v16.3 State Reconciliation: Synchronize virtual_inventory with
        DMarket's authoritative state.

        1. Updates asset_status table (trade_protected, reverted, active)
        2. Detects phantom items (in virtual_inventory but not in real inventory)

        Does nothing in DRY_RUN. An unread inventory (None) or fewer than _EMPTY_ANSWERS empty
        answers in a row write nothing off: a failure must not turn items into phantoms.
        """
        if Config.DRY_RUN:
            return

        try:
            # 1. Fetch detailed inventory from DMarket
            inv_items = await self.client.get_user_inventory_detailed(game_id, limit=100)
            if inv_items is None:  # the client has caught the error and logged it itself
                self._sync_failed("inventory not read")
                return
            self._empty_answers = 0 if inv_items else self._empty_answers + 1
            if not inv_items and self._empty_answers < _EMPTY_ANSWERS:
                return

            # Build set of real item IDs from DMarket
            real_item_ids: set[str] = set()
            gone_ids: set[str] = set()  # still shown, but the money may be back already
            updated_count = 0
            for item in inv_items:
                item_id = item.get("itemId", "")
                if not item_id:
                    continue
                real_item_ids.add(item_id)
                status = item.get("status", "active")
                if status in ("reverted", "sold"):
                    gone_ids.add(item_id)
                finalization_time = item.get("FinalizationTime", 0.0)
                title = get_item_title(item)

                old_status = await price_db.run_in_thread(price_db.get_asset_status, item_id)  # P2-17: async
                if not old_status or old_status["status"] != status:
                    await price_db.run_in_thread(price_db.update_asset_status, item_id, title, status, finalization_time)  # P2-17: async
                    updated_count += 1
                    if status == "reverted":
                        logger.warning(
                            f"[STATUS] Asset {title} ({item_id}) was REVERTED by DMarket"
                        )
                    elif status == "trade_protected":
                        logger.info(
                            f"[STATUS] Asset {title} ({item_id}) is trade_protected "
                            f"until {finalization_time}"
                        )

            if updated_count > 0:
                logger.info(f"[STATUS-SYNC] Updated {updated_count} asset statuses")

            # 2. v16.3: State Reconciliation — detect phantom items
            virtual_idle = await price_db.run_in_thread(price_db.get_virtual_inventory, "idle", False)  # P2-17: async
            phantom_count = 0
            confirmed: set[int] = set()
            for vitem in virtual_idle:
                dm_item_id = vitem.get("dm_item_id", "")
                if dm_item_id and dm_item_id not in real_item_ids:
                    # Item is in virtual_inventory but not in real DMarket inventory
                    await price_db.run_in_thread(price_db.update_virtual_status, vitem["id"], "phantom")  # P2-17: async
                    phantom_count += 1
                    logger.warning(
                        f"[RECONCILE] Phantom item detected: {vitem.get('hash_name', '?')} "
                        f"(dm_item_id={dm_item_id}) — marked as phantom"
                    )
                elif dm_item_id and dm_item_id not in gone_ids:
                    confirmed.add(int(vitem["id"]))
            self.risk.confirm_buys(confirmed)

            if phantom_count > 0:
                logger.warning(f"[RECONCILE] {phantom_count} phantom items detected")

            if self._sync_failing:
                self._sync_failing = False
                logger.info("[STATUS-SYNC] inventory check works again")

#             # 3. Cross-check with transaction history for rollbacks
#             txs = await self.client.get_transaction_history(days=7, limit=50)
#             reverted_count = 0
#             for tx in txs:
#                 if tx.get("type") == "reverted" or tx.get("status") == "reverted":
#                     item_id = tx.get("itemId", "")
#                     if item_id and await price_db.run_in_thread(price_db.is_known_item, item_id):  # P2-17: async
#                         if await price_db.run_in_thread(price_db.get_asset_status, item_id):  # P2-17: async
#                             await price_db.run_in_thread(price_db.mark_reverted, item_id)  # P2-17: async
#                             reverted_count += 1
#             if reverted_count > 0:
#                 logger.warning(
#                     f"[STATUS-SYNC] {reverted_count} newly-reverted items detected"
#                 )

        except Exception as e:
            # Only the type: the text of an API error may carry the response
            self._sync_failed(type(e).__name__)

    def _sync_failed(self, reason: str) -> None:
        """Warn once per series of failures; a completed check ends the series."""
        if self._sync_failing:
            return
        self._sync_failing = True
        logger.warning(
            f"[STATUS-SYNC] inventory check failed ({reason}): "
            "reverted and missing items may go unnoticed until it works again"
        )

    async def _skip_if_locked(self, item_id: str, title: str) -> bool:
        """
        Returns True if the item should be SKIPPED due to:
        - We already own it (would double-buy)
        - It's currently trade_protected
        - It's been reverted
        """
        if await price_db.run_in_thread(price_db.is_known_item, item_id):
            asset = await price_db.run_in_thread(price_db.get_asset_status, item_id)
            if asset:
                if asset["status"] == "reverted":
                    logger.debug(f"[SKIP] {title} was reverted, skipping")
                    return True
                if asset["status"] == "trade_protected":
                    fin = asset["finalization_time"]
                    if fin <= 0 or fin > clock.now_ts():
                        logger.debug(f"[SKIP] {title} is trade_protected")
                        return True
        return False
