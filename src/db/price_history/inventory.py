"""
inventory.py — virtual_inventory + decision_logs + missed_opportunities.

Mixin with the sandbox-side inventory tables. Mixed into
`PriceHistoryDB` (see `core.py`).

v12.7: write methods wrapped with @with_db_retry so concurrent
background-task writes retry on transient 'database is locked'.
The hot-path sniping loop calls add_virtual_item, update_virtual_status,
mark_listed, etc. on every buy/sell — losing one of these due to a
lock contention would mean a lost trade record or a stale inventory
state.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from typing import Any

from src.db.db_lock import with_db_lock
from src.db.db_retry import with_db_retry
from src.utils import clock

logger = logging.getLogger("PriceHistoryDB")


class _InventoryMixin:
    """Virtual inventory tables (sandbox OLTP)."""

    # These attributes are set on the instance by PriceHistoryDB.__init__
    state_conn: Any  # sqlite3.Connection
    data_dir: Any  # pathlib.Path
    state_path: Any  # pathlib.Path

    # ------------------------------------------------------------------
    # Virtual Assets (STATE)
    # ------------------------------------------------------------------
    @with_db_retry(operation_name="add_virtual_item")
    @with_db_lock
    def add_virtual_item(
        self, hash_name: str, buy_price: float, trade_lock_hours: int = 0,
        exclusive: bool = False,
        strategy: str | None = None,
        demand_ratio: float = 0.0,
        obi_score: float = 0.0,
        hold_days: float = 0.0,
        status: str = "idle",
        simulated: bool = False,
        offer_attr_id: str = "",
    ) -> None:
        """Add item to virtual sandbox inventory (v9.0 with Trade Lock).

        simulated: bought in DRY_RUN; never linked to a real item of the account.
        exclusive: mark item as keep-forever (skipped during auto-resale).
        strategy: trading strategy name (e.g., "demand", "intra_spread").
        demand_ratio: Queue Imbalance ratio (bid_count / ask_count).
        obi_score: Order Book Imbalance score [-1, 1].
        hold_days: Expected hold time in days.
        status: 'pending' for a buy that was sent but whose answer was lost.
        offer_attr_id: attributes.id of the bought market offer; "" = unknown.
        """
        now = clock.now_ts()
        unlock_at = now + (trade_lock_hours * 3600)
        with self.state_conn:
            self.state_conn.execute(
                "INSERT INTO virtual_inventory "
                "(hash_name, buy_price, acquired_at, unlock_at, status, exclusive, "
                "strategy, demand_ratio, obi_score, hold_days, simulated, offer_attr_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (hash_name, buy_price, now, unlock_at, status, 1 if exclusive else 0,
                 strategy, demand_ratio, obi_score, hold_days, int(simulated), offer_attr_id or None),
            )
        logger.info(
            f"📦 [DB] Virtual item added: {hash_name} "
            f"(Unlocked at: {time.ctime(unlock_at)}, exclusive={exclusive}, "
            f"strategy={strategy}, demand_ratio={demand_ratio:.1f})"
        )

    @with_db_lock
    def mark_exclusive(self, row_id: int) -> None:
        """Mark a virtual_inventory row as exclusive (keep-forever)."""
        with self.state_conn:
            self.state_conn.execute(
                "UPDATE virtual_inventory SET exclusive = 1 WHERE id = ?",
                (row_id,),
            )

    @with_db_lock
    def get_virtual_inventory(
        self, status: str = "idle", only_unlocked: bool = False
    ) -> list[dict[str, object]]:
        """Fetch virtual items. v9.0 adds only_unlocked filter."""
        query = "SELECT id, hash_name, buy_price, sell_price, fee_paid, profit, status, acquired_at, unlock_at, sold_at, dm_item_id, dm_offer_id, listed_at, list_error, funds_hold_until, rollback_refund, strategy, exclusive FROM virtual_inventory WHERE status = ?"
        params = [status]

        if only_unlocked:
            query += " AND unlock_at <= ?"
            params.append(clock.now_ts())  # type: ignore[arg-type]

        return [dict(r) for r in self.state_conn.execute(query, params).fetchall()]

    @with_db_lock
    def get_total_equity(self, current_balance: float) -> dict[str, float]:
        """Sandbox v9.5: Calculates Total Equity (Cash + Virtual Asset Value).
        v13.1: includes frozen_funds from Trade Protection holds."""
        row = self.state_conn.execute(
            "SELECT SUM(buy_price) as total_value, COUNT(*) as item_count "
            # 'phantom' is not in the real inventory any more, 'pending' is not there yet
            "FROM virtual_inventory WHERE status NOT IN ('sold', 'phantom', 'failed', 'pending')"
        ).fetchone()

        asset_value = row["total_value"] or 0.0
        item_count = row["item_count"] or 0

        frozen = self.get_frozen_funds()

        return {
            "cash": current_balance,
            "frozen": frozen,
            "available": max(0.0, current_balance - frozen),
            "assets": asset_value,
            "total": current_balance + asset_value,
            "count": item_count,
        }

    @with_db_lock
    def get_simulated_cash_delta(self) -> float:
        """How far the simulated trades moved the cash: paid for open items, received for sold ones.

        The same rows as get_total_equity, so cash + open items = start balance + realized profit.
        """
        row = self.state_conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN status = 'sold' "
            "THEN COALESCE(sell_price, 0) - COALESCE(fee_paid, 0) ELSE 0 END - buy_price), 0) AS delta "
            "FROM virtual_inventory "
            "WHERE status NOT IN ('phantom', 'failed', 'pending') AND COALESCE(rollback_refund, 0) = 0"
        ).fetchone()
        return float(row["delta"])

    @with_db_lock
    def get_frozen_funds(self) -> float:
        """Total sell_price of sold items whose funds are still held (Trade Protection)."""
        now = clock.now_ts()
        row = self.state_conn.execute(
            "SELECT SUM(sell_price) as total FROM virtual_inventory "
            "WHERE status = 'sold' AND funds_hold_until IS NOT NULL AND funds_hold_until > ?",
            (now,),
        ).fetchone()
        return float(row["total"] or 0.0)

    @with_db_lock
    def set_funds_hold(self, row_id: int, hold_until: float) -> None:
        """Mark a sold item's proceeds as frozen until hold_until."""
        with self.state_conn:
            self.state_conn.execute(
                "UPDATE virtual_inventory SET funds_hold_until = ? WHERE id = ?",
                (hold_until, row_id),
            )

    @with_db_lock
    def set_rollback_refund(self, dm_offer_id: str) -> None:
        """Close the row as a reverted sale: no revenue, no fee, no profit, nothing on hold."""
        row = self.find_by_dm_offer_id(dm_offer_id)
        if row:
            with self.state_conn:
                self.state_conn.execute(
                    "UPDATE virtual_inventory SET status = 'sold', rollback_refund = 1, "
                    "sell_price = 0, fee_paid = 0, profit = 0, funds_hold_until = NULL, "
                    "sold_at = COALESCE(sold_at, ?) WHERE id = ?",
                    (clock.now_ts(), int(row["id"])),
                )

    @with_db_retry(operation_name="restore_virtual_item")
    @with_db_lock
    def restore_virtual_item(self, row_id: int) -> None:
        """Back to 'idle' with the same buy price: the item is in the DMarket inventory again."""
        with self.state_conn:
            self.state_conn.execute(
                "UPDATE virtual_inventory SET status = 'idle', rollback_refund = 0, "
                "sell_price = NULL, fee_paid = NULL, profit = NULL, sold_at = NULL, "
                "funds_hold_until = NULL, dm_offer_id = NULL, listed_at = NULL, list_error = NULL "
                "WHERE id = ?",
                (row_id,),
            )

    @with_db_lock
    def release_expired_funds(self) -> int:
        """Release funds holds that have expired. Returns count of released items."""
        now = clock.now_ts()
        with self.state_conn:
            cursor = self.state_conn.execute(
                "UPDATE virtual_inventory SET funds_hold_until = NULL "
                "WHERE funds_hold_until IS NOT NULL AND funds_hold_until <= ?",
                (now,),
            )
            return cursor.rowcount

    @with_db_lock
    def calculate_vwap(self, hash_name: str) -> float:
        """Calculates Volume-Weighted Average Price for currently held items."""
        row = self.state_conn.execute(
            "SELECT AVG(buy_price) as avg_price FROM virtual_inventory "
            "WHERE hash_name = ? AND status NOT IN ('sold', 'phantom', 'failed', 'pending')",
            (hash_name,),
        ).fetchone()
        return row["avg_price"] or 0.0

    def _sanitize_tag(self, tag: str) -> str:
        """Sanitize tag to prevent path traversal. Only alphanumeric, underscore, hyphen."""
        sanitized = re.sub(r'[^a-zA-Z0-9_-]', '_', tag)
        if sanitized != tag:
            logger.warning(f"Sanitized backup tag '{tag}' → '{sanitized}'")
        return sanitized[:128]

    @with_db_retry(operation_name="update_virtual_status")
    @with_db_lock
    def update_virtual_status(self, item_id: int, new_status: str) -> None:
        with self.state_conn:
            self.state_conn.execute(
                "UPDATE virtual_inventory SET status = ? WHERE id = ?",
                (new_status, item_id),
            )

    @with_db_retry(operation_name="record_virtual_sale")
    @with_db_lock
    def record_virtual_sale(self, item_id: int, sell_price: float, fee_paid: float) -> None:
        """sell_price is before the fee, fee_paid is an amount in USD, not a rate.

        Profit is 0 for a row with buy_price 0 (the owner's own item). An unknown id is ignored.
        """
        with self.state_conn:
            row = self.state_conn.execute(
                "SELECT buy_price FROM virtual_inventory WHERE id = ?", (item_id,)
            ).fetchone()
            if not row:
                return
            # Buy price 0 = the owner's own item: the bot earned nothing on it
            profit = sell_price - row["buy_price"] - fee_paid if row["buy_price"] > 0 else 0.0
            self.state_conn.execute(
                """UPDATE virtual_inventory
                   SET status = 'sold', sell_price = ?, fee_paid = ?, profit = ?, sold_at = ?
                   WHERE id = ?""",
                (sell_price, fee_paid, profit, clock.now_ts(), item_id),
            )

    # ------------------------------------------------------------------
    # v12.5: Production sell-side helpers
    # ------------------------------------------------------------------
    @with_db_retry(operation_name="attach_dm_item_id")
    @with_db_lock
    def attach_dm_item_id(self, row_id: int, dm_item_id: str) -> None:
        """Link a virtual_inventory row to its real DMarket itemId.

        Called when we either:
        - Bought an item and DMarket returned the itemId in the buy response
        - Pulled an item from DMarket inventory sync and want to track it locally
        """
        if not dm_item_id:
            return
        with self.state_conn:
            self.state_conn.execute(
                "UPDATE virtual_inventory SET dm_item_id = ? WHERE id = ?",
                (dm_item_id, row_id),
            )

    @with_db_retry(operation_name="expire_pending_buys")
    @with_db_lock
    def expire_pending_buys(self, max_age_seconds: float) -> list[tuple[str, float]]:
        """Close buys whose answer was lost and whose item never came. Returns (title, price paid) of each.

        Closed as 'failed', so a later copy of the item is never linked to this buy (it is the owner's).
        The caller reports them, so the closing is not silent.
        """
        with self.state_conn:
            rows = self.state_conn.execute(
                "UPDATE virtual_inventory SET status = 'failed' "
                "WHERE status = 'pending' AND acquired_at < ? "
                "RETURNING hash_name, buy_price",
                (clock.now_ts() - max_age_seconds,),
            ).fetchall()
        return [(row["hash_name"], float(row["buy_price"])) for row in rows]

    @with_db_retry(operation_name="close_undelivered_buys")
    @with_db_lock
    def close_undelivered_buys(self, max_age_seconds: float) -> list[tuple[str, float]]:
        """Close accepted buys whose item has not come `max_age_seconds` after its lock ended.

        Returns (title, price paid) of each. Such a row is counted in the equity but can never be sold.
        """
        with self.state_conn:
            rows = self.state_conn.execute(
                "UPDATE virtual_inventory SET status = 'failed' "
                "WHERE status = 'idle' AND simulated = 0 AND buy_price > 0 "
                "AND (dm_item_id IS NULL OR dm_item_id = '') AND unlock_at < ? "
                "RETURNING hash_name, buy_price",
                (clock.now_ts() - max_age_seconds,),
            ).fetchall()
        return [(row["hash_name"], float(row["buy_price"])) for row in rows]

    @with_db_lock
    def get_open_and_lost_buys(self, known: set[int]) -> tuple[set[int], dict[int, float]]:
        """Bought rows that may still be cancelled, and the price of those of `known` written off."""
        open_rows = self.state_conn.execute(
            "SELECT id FROM virtual_inventory WHERE status = 'idle' AND simulated = 0 AND buy_price > 0"
        ).fetchall()
        lost = self.state_conn.execute(
            "SELECT id, buy_price FROM virtual_inventory "
            "WHERE status IN ('failed', 'phantom') AND id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(known)),),
        ).fetchall()
        return {int(r["id"]) for r in open_rows}, {int(r["id"]): float(r["buy_price"]) for r in lost}

    @with_db_lock
    def get_trade_totals(self) -> tuple[float, float]:
        """What all real buys of the bot cost, in any status, and what its real sales brought after the fee."""
        row = self.state_conn.execute(
            "SELECT COALESCE(SUM(MAX(buy_price, 0)), 0) AS bought, "
            "COALESCE(SUM(CASE WHEN status = 'sold' AND COALESCE(rollback_refund, 0) = 0 "
            "THEN COALESCE(sell_price, 0) - COALESCE(fee_paid, 0) ELSE 0 END), 0) AS sold "
            "FROM virtual_inventory WHERE simulated = 0"
        ).fetchone()
        return float(row["bought"]), float(row["sold"])

    @with_db_lock
    def find_by_dm_item_id(self, dm_item_id: str) -> sqlite3.Row | None:
        """Look up virtual_inventory by DMarket's itemId (for inventory sync)."""
        if not dm_item_id:
            return None
        return self.state_conn.execute(
            "SELECT id, hash_name, buy_price, sell_price, fee_paid, profit, status, acquired_at, unlock_at, sold_at, dm_item_id, dm_offer_id, listed_at, list_error, funds_hold_until, rollback_refund FROM virtual_inventory WHERE dm_item_id = ? ORDER BY id DESC LIMIT 1",
            (dm_item_id,),
        ).fetchone()

    @with_db_lock
    def find_by_dm_offer_id(self, dm_offer_id: str) -> sqlite3.Row | None:
        """Look up virtual_inventory by DMarket's offerId (for sell notifications)."""
        if not dm_offer_id:
            return None
        return self.state_conn.execute(
            "SELECT id, hash_name, buy_price, sell_price, fee_paid, profit, status, acquired_at, unlock_at, sold_at, dm_item_id, dm_offer_id, listed_at, list_error, funds_hold_until, rollback_refund FROM virtual_inventory WHERE dm_offer_id = ? ORDER BY id DESC LIMIT 1",
            (dm_offer_id,),
        ).fetchone()

    @with_db_retry(operation_name="mark_listed")
    @with_db_lock
    def mark_listed(self, row_id: int, dm_offer_id: str, list_price: float) -> None:
        """Mark a virtual item as successfully listed on DMarket.

        Status flow: idle → listed (or re-listed: selling → listed).
        listed_at is the timestamp used by reprice_unsold_offers to detect
        stale listings (older than REPRICE_AFTER_HOURS).
        """
        with self.state_conn:
            self.state_conn.execute(
                """UPDATE virtual_inventory
                   SET status = 'listed',
                       dm_offer_id = ?,
                       sell_price = ?,
                       listed_at = ?,
                       list_error = NULL
                   WHERE id = ?""",
                (dm_offer_id, list_price, clock.now_ts(), row_id),
            )

    @with_db_retry(operation_name="mark_list_failed")
    @with_db_lock
    def mark_list_failed(self, row_id: int, error_msg: str) -> None:
        """Record a failed listing attempt; status stays 'idle' so we retry next cycle."""
        with self.state_conn:
            self.state_conn.execute(
                """UPDATE virtual_inventory
                   SET list_error = ?
                   WHERE id = ?""",
                (error_msg[:500] if error_msg else None, row_id),
            )

    @with_db_lock
    def get_stale_listings(self, max_age_seconds: int) -> list[sqlite3.Row]:
        """Get items that have been listed for >max_age_seconds.

        Used by reprice_unsold_offers to find listings that haven't sold.
        """
        cutoff = clock.now_ts() - max_age_seconds
        return self.state_conn.execute(
            """SELECT id, hash_name, buy_price, sell_price, fee_paid, profit, status,
                      acquired_at, unlock_at, sold_at, dm_item_id, dm_offer_id,
                      listed_at, list_error, funds_hold_until, rollback_refund
               FROM virtual_inventory
               WHERE status = 'listed'
                 AND listed_at IS NOT NULL
                 AND listed_at < ?
               ORDER BY listed_at ASC""",
            (cutoff,),
        ).fetchall()

    @with_db_lock
    def get_recent_sales(self, since_ts: float) -> list[sqlite3.Row]:
        """Get items sold since timestamp (for daily PnL calc)."""
        return self.state_conn.execute(
            """SELECT id, hash_name, buy_price, sell_price, fee_paid, profit, status,
                      acquired_at, unlock_at, sold_at, dm_item_id, dm_offer_id,
                      listed_at, list_error, funds_hold_until, rollback_refund
               FROM virtual_inventory
               WHERE status = 'sold' AND sold_at > ?
               ORDER BY sold_at DESC""",
            (since_ts,),
        ).fetchall()

    @with_db_lock
    def get_virtual_inventory_locked_value(self) -> float:
        """v14.4: Total USD value of idle-but-trade-locked items."""
        now = clock.now_ts()
        row = self.state_conn.execute(
            "SELECT COALESCE(SUM(buy_price), 0) as total "
            "FROM virtual_inventory "
            "WHERE status = 'idle' AND unlock_at > ?",
            (now,),
        ).fetchone()
        return float(row["total"] or 0)

    @with_db_lock
    def get_virtual_inventory_weekly_sales(self) -> float:
        """v14.4: Total USD sales in the last 7 days."""
        cutoff = clock.now_ts() - 7 * 24 * 3600
        row = self.state_conn.execute(
            "SELECT COALESCE(SUM(sell_price - fee_paid), 0) as total "
            "FROM virtual_inventory "
            "WHERE status = 'sold' AND sold_at > ?",
            (cutoff,),
        ).fetchone()
        return float(row["total"] or 0)
