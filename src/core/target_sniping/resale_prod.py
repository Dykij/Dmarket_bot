"""
resale_prod.py — PROD-mode helpers for the resale pipeline (real DMarket API).

Mixed into SnipingLoop via _ResaleMixin (see resale.py).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp

from src.core.target_sniping.resale_pricing import calculate_list_price

try:
    import msgspec
except ImportError:
    msgspec = None  # type: ignore[assignment]


from src.config import Config  # noqa: F401
from src.core.target_sniping.resale_results import (  # noqa: F401
    _is_definite_rejection,
    _is_unknown_outcome,
    _min_list_price,
    _parse_batch_create_results,
    _transient_failed_ids,
)
from src.db.price_history import price_db
from src.utils import clock
from src.utils.fee_utils import get_total_fee_rate

# P1-1: Lazy import

logger = logging.getLogger("SnipingBot")

def _get_notifier():
    """P1-1: Lazy import notifier to avoid core->telegram coupling at import time."""
    from src.telegram.notifier import notifier
    return notifier


# A sale can be reverted until Trade Protection ends (7 days after it). Sold rows are watched
# for longer: the bot may have been off, and the sale is dated by when the bot noticed it.
REVERT_WATCH_SECONDS = 14 * 24 * 3600


async def _record_confirmed_buy(title: str, buy_price: float) -> None:
    """A buy whose answer was lost turned out to be successful: add it to the trade history."""
    logger.warning(f"[SYNC] {title}: buy at ${buy_price:.2f} without an answer is confirmed by the inventory")
    try:
        from src.db.profit_tracker import db as profit_db
        await asyncio.to_thread(profit_db.record_buy, title, buy_price)
    except Exception as e:
        logger.warning(f"profit_tracker.record_buy failed: {e}")


async def _record_revert(bot: Any, row: Any, *, counted_as_sale: bool) -> None:
    """The sale was reverted: there is no revenue, and a profit already counted is taken back.

    The docs promise the refund to the BUYER and say nothing about the seller's item, so the
    row stays closed until the inventory sync sees the item again (_sync_real_inventory).
    """
    title = row["hash_name"]
    if float(row["buy_price"] or 0) <= 0:
        counted_as_sale = False  # the owner's own item: its sale was not counted either
    profit = float(row["profit"] or 0) if counted_as_sale else 0.0
    sell_price = float(row["sell_price"] or 0)
    await price_db.run_in_thread(price_db.set_rollback_refund, row["dm_offer_id"])
    logger.warning(f"[ROLLBACK] {title}: the sale was reverted, no revenue (profit taken back: ${profit:+.2f})")
    if counted_as_sale:
        try:
            from src.db.profit_tracker import db as profit_db
            await asyncio.to_thread(profit_db.record_revert, title, sell_price)
        except Exception as e:
            logger.warning(f"profit_tracker.record_revert failed: {e}")
        # Only a lost profit: a reverted loss must not widen today's loss limit
        if profit > 0 and hasattr(bot, "risk"):
            bot.risk.record_trade_outcome(pnl_usd=-profit, trade_type="revert", item_title=title)
        # The trade history already forgets a reverted sale; the Kelly statistics must do the same
        if hasattr(bot, "risk"):
            bot.risk.undo_sale_statistics(profit)
    task = asyncio.create_task(
        _get_notifier().custom(
            f"Продажа отменена (Trade Protection): {title}. Проверьте инвентарь и баланс на DMarket.",
            severity="warning",
        )
    )
    bot._background_tasks = getattr(bot, "_background_tasks", set())
    bot._background_tasks.add(task)
    task.add_done_callback(bot._background_tasks.discard)


async def _report_late_arrival(bot: Any, title: str, price: float) -> None:
    """An item came after its buy was closed as failed: recorded as the owner's copy, not linked."""
    logger.warning(f"[SYNC] {title}: arrived after its buy (${price:.2f}) was closed as failed; not linked")
    task = asyncio.create_task(
        _get_notifier().custom(
            f"Предмет {title} пришёл в инвентарь после того, как его покупка за ${price:.2f} "
            "была закрыта как неудачная. Записан как ваша копия без цены, не продаётся. "
            "Если это была ваша покупка, проверьте расчёты.",
            severity="warning",
        )
    )
    bot._background_tasks = getattr(bot, "_background_tasks", set())
    bot._background_tasks.add(task)
    task.add_done_callback(bot._background_tasks.discard)


async def _report_expired_buys(bot: Any, buys: list[tuple[str, float]]) -> None:
    """Buys without an answer whose item did not come in 24 h: closed as failed, and the owner is told."""
    names = ", ".join(f"{title} (${price:.2f})" for title, price in buys)
    logger.warning(f"[SYNC] buys without an answer, item not seen in 24 h, closed as failed: {names}")
    task = asyncio.create_task(
        _get_notifier().custom(
            f"Покупки без ответа DMarket не пришли в инвентарь за 24 ч и закрыты как неудачные: {names}. "
            "Если предмет появится позже, он будет записан как ваша копия без цены и продаваться не будет. "
            "Проверьте инвентарь и баланс.",
            severity="warning",
        )
    )
    bot._background_tasks = getattr(bot, "_background_tasks", set())
    bot._background_tasks.add(task)
    task.add_done_callback(bot._background_tasks.discard)


async def _report_undelivered(bot: Any, buys: list[tuple[str, float]]) -> None:
    """DMarket accepted these buys, but the items never entered the inventory."""
    names = ", ".join(f"{title} (${price:.2f})" for title, price in buys)
    logger.warning(f"[SYNC] accepted buys without an item, closed as failed: {names}")
    try:
        from src.db.profit_tracker import db as profit_db
        for title, price in buys:
            await asyncio.to_thread(profit_db.forget_buy, title, price)
    except Exception as e:
        logger.warning(f"profit_tracker.forget_buy failed: {e}")
    task = asyncio.create_task(
        _get_notifier().custom(
            f"Купленные предметы не пришли в инвентарь: {names}. Проверьте, вернулись ли деньги на баланс DMarket.",
            severity="warning",
        )
    )
    bot._background_tasks = getattr(bot, "_background_tasks", set())
    bot._background_tasks.add(task)
    task.add_done_callback(bot._background_tasks.discard)


class _ResaleProdMixin:
    """Production resale — real DMarket API calls."""

    client: Any
    _sales_checked: bool

    async def _sync_real_inventory(self, game_id: str) -> int:
        """
        PROD: Pull DMarket inventory and ensure every item is in our
        local virtual_inventory with its real dm_item_id. Returns count
        of newly linked items.
        """
        from src.core.target_sniping.resale_constants import (
            INVENTORY_SYNC_MAX_PAGES,
            PENDING_BUY_SECONDS,
        )

        complete = False  # every page was read
        new_count = 0
        cursor: str | None = None
        for _ in range(INVENTORY_SYNC_MAX_PAGES):
            try:
                resp = await self.client.get_user_inventory(
                    game_id=game_id, limit=50, cursor=cursor
                )
            except Exception as e:
                logger.debug(f"get_user_inventory failed: {e}")
                break
            items = resp.get("objects")
            if not items:
                # An answer without the list, or an empty page with a cursor, is not the end
                complete = items is not None and not resp.get("cursor")
                break
            for it in items:
                dm_item_id = it.get("itemId", "")
                title = it.get("title", "")
                if not dm_item_id or not title:
                    continue
                # v2 inventory: inMarket=False means the item is still in the
                # Steam inventory; its id is composite and a dmarket listing
                # with it answers 400. None (flag absent) keeps old behaviour.
                if it.get("inMarket") is False:
                    continue
                tracked = await price_db.run_in_thread(price_db.find_by_dm_item_id, dm_item_id)  # P2-17: async
                if tracked is not None:
                    # Written off (phantom) or its sale was reverted, but the item is here
                    # again: put it back, otherwise the bot never sells it.
                    if tracked["status"] == "phantom" or tracked["rollback_refund"]:
                        await price_db.run_in_thread(price_db.restore_virtual_item, int(tracked["id"]))
                        logger.warning(f"[SYNC] {title} ({dm_item_id}) is back in the inventory")
                        new_count += 1
                    continue
                # Bought rows are recorded WITHOUT dm_item_id (the offers-buy
                # response carries no item ids). Link the oldest such row of the
                # same title instead of inserting a duplicate; confirmed buys
                # ('idle') go before buys whose answer was lost ('pending'). A buy simulated in
                # DRY_RUN is not on the account: this copy would be the owner's own.
                # First by the offer's attributes.id, kept with the buy (v5 column offer_attr_id);
                # title only when no buy has that id, e.g. the id was not known at the buy.
                unlinked = None
                if dm_item_id:
                    unlinked = await price_db.run_in_thread(
                        price_db.execute_and_fetchone,
                        "SELECT id, status, buy_price FROM virtual_inventory "
                        "WHERE offer_attr_id = ? AND hash_name = ? AND status IN ('idle', 'pending') "
                        "AND simulated = 0 AND (dm_item_id IS NULL OR dm_item_id = '') "
                        "ORDER BY status ASC, id ASC LIMIT 1",
                        (dm_item_id, title),
                    )
                linked_by_id = unlinked is not None
                if not unlinked:
                    unlinked = await price_db.run_in_thread(
                        price_db.execute_and_fetchone,
                        "SELECT id, status, buy_price FROM virtual_inventory "
                        "WHERE hash_name = ? AND status IN ('idle', 'pending') AND simulated = 0 "
                        "AND (dm_item_id IS NULL OR dm_item_id = '') "
                        "ORDER BY status ASC, id ASC LIMIT 1",
                        (title,),
                    )
                if unlinked:
                    # Связь по названию: при нескольких непривязанных покупках одного названия выбор
                    # произвольный (старейшая). Владелец должен это видеть.
                    same = await price_db.run_in_thread(
                        price_db.execute_and_fetchone,
                        "SELECT COUNT(*) AS n FROM virtual_inventory WHERE hash_name = ? "
                        "AND status IN ('idle', 'pending') AND simulated = 0 "
                        "AND (dm_item_id IS NULL OR dm_item_id = '')",
                        (title,),
                    )
                    if not linked_by_id and same and int(same["n"]) > 1:
                        logger.warning(
                            f"[SYNC] {title}: {int(same['n'])} unlinked buys of this title; the item is linked "
                            "to the oldest one by title, the match is ambiguous"
                        )
                    row_id = int(unlinked["id"])
                    await price_db.run_in_thread(price_db.attach_dm_item_id, row_id, dm_item_id)
                    if unlinked["status"] == "pending":
                        await price_db.run_in_thread(price_db.update_virtual_status, row_id, "idle")
                        await _record_confirmed_buy(title, float(unlinked["buy_price"]))
                    new_count += 1
                    continue
                # Not bought by the bot: it is the owner's own copy, even if the bot traded the
                # same title before. Price 0.0 = unknown, and such a row is never listed.
                # A buy of this title closed as failed (no item seen in time) may be the same
                # item arriving late: that is not linked, but the owner is told.
                late = await price_db.run_in_thread(
                    price_db.execute_and_fetchone,
                    "SELECT buy_price FROM virtual_inventory WHERE hash_name = ? AND status = 'failed' "
                    "AND simulated = 0 AND buy_price > 0 AND (dm_item_id IS NULL OR dm_item_id = '') "
                    "ORDER BY id DESC LIMIT 1",
                    (title,),
                )
                if late:
                    await _report_late_arrival(self, title, float(late["buy_price"]))
                logger.warning(
                    f"[SYNC] {title} ({dm_item_id}): buy price unknown, the bot will not sell it"
                )
                # v15.10: Single INSERT with dm_item_id to avoid phantom rows on crash
                await price_db.run_in_thread(
                    price_db.execute_and_get_lastrowid,
                    "INSERT INTO virtual_inventory "
                    "(hash_name, buy_price, status, acquired_at, unlock_at, dm_item_id) "
                    "VALUES (?, 0.0, 'idle', ?, ?, ?)",
                    (title, time.time(), time.time(), dm_item_id),
                )
                new_count += 1
            cursor = resp.get("cursor")
            if not cursor:  # spec v2.0.0: "Empty when there are no more pages"
                complete = True
                break
        if complete:
            # Only after the whole inventory was read: a buy may be older than the limit simply
            # because the bot was off, and its item must be linked first
            expired = await price_db.run_in_thread(price_db.expire_pending_buys, PENDING_BUY_SECONDS)
            if expired:
                await _report_expired_buys(self, expired)
            # An accepted buy (TxPending) is not final either: the purchase may have been cancelled
            lost = await price_db.run_in_thread(price_db.close_undelivered_buys, PENDING_BUY_SECONDS)
            if lost:
                await _report_undelivered(self, lost)
        return new_count

    async def _check_external_sales(self, game_id: str) -> int:
        """
        PROD: For every `listed` local item, check if its dm_offer_id
        has been closed in DMarket's user-offers/closed. If so, mark
        it sold locally and notify. Returns count of newly-detected sells.

        v13.1: Handles Trade Protection funds hold and reverted sales, including sales
        already recorded as sold: `trade_protected` can still turn into `reverted`.
        """
        listed = await price_db.run_in_thread(price_db.get_virtual_inventory, "listed")  # P2-17: async
        recent = await price_db.run_in_thread(
            price_db.get_recent_sales, clock.now_ts() - REVERT_WATCH_SECONDS
        )
        sold = [it for it in recent if it["dm_offer_id"] and not it["rollback_refund"]]
        if not listed and not sold:
            self._sales_checked = True
            return 0
        detected = 0
        whole_list = False
        # Follow the cursor until every listed or sold offer is found, the pages end,
        # the server repeats a cursor (ignores it) or a page adds nothing new.
        wanted = {it["dm_offer_id"] for it in (*listed, *sold) if it["dm_offer_id"]}
        closed_by_id: dict[str, dict[str, Any]] = {}
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for _page in range(10):
            try:
                closed_resp = await self.client.get_user_closed_offers(
                    game_id=game_id, limit=50, cursor=cursor
                )
            except Exception as e:
                logger.debug(f"get_user_closed_offers failed: {e}")
                if not closed_by_id:
                    return 0
                break
            added = 0
            for o in closed_resp.get("objects", []):
                oid = o.get("offerId", "")
                if oid and oid not in closed_by_id:
                    closed_by_id[oid] = o  # v13.1: full record keyed by offerId
                    added += 1
            cursor = closed_resp.get("cursor")
            whole_list = wanted.issubset(closed_by_id) or (not cursor and closed_resp.get("read", True))
            if (
                not cursor
                or cursor in seen_cursors
                or added == 0
                or wanted.issubset(closed_by_id)
            ):
                break
            seen_cursors.add(cursor)
        for it in sold:
            if closed_by_id.get(it["dm_offer_id"], {}).get("status") == "reverted":
                await _record_revert(self, it, counted_as_sale=True)
                detected += 1
        for it in listed:
            offer_id = it["dm_offer_id"] or ""
            if not offer_id or offer_id not in closed_by_id:
                continue
            match = closed_by_id[offer_id]
            closed_status = match.get("status", "")
            if closed_status not in ("successful", "trade_protected", "reverted"):
                logger.warning(
                    f"[SELL-CHECK] unknown closed status {closed_status!r} for "
                    f"offer {offer_id}; not treated as a sale"
                )
                continue
            if closed_status == "reverted":
                await _record_revert(self, it, counted_as_sale=False)
                detected += 1
                continue
            sell_price = 0.0
            fee = 0.0
            # closed offers report the price in DOLLARS (client normalizes to
            # price_usd); fee_usd is DMarket's actual fee when present.
            sell_price = float(match.get("price_usd") or 0.0)
            fee_usd = match.get("fee_usd")
            if sell_price > 0 and fee_usd is not None and 0 <= fee_usd < sell_price:
                fee = round(float(fee_usd), 4)
            else:
                fee = round(sell_price * get_total_fee_rate(it["hash_name"], sell_price), 4)
            # Fall back to our last known listed price if closed records
            # are paginated away.
            if sell_price <= 0:
                sell_price = float(it["sell_price"] or 0)
                fee = round(sell_price * get_total_fee_rate(it["hash_name"], sell_price), 4)
            if sell_price <= 0:
                continue
            await price_db.run_in_thread(price_db.record_virtual_sale, int(it["id"]), sell_price, fee)  # P2-17: async
            # v13.1: Track funds hold from Trade Protection
            finalization_time = float(match.get("finalization_time") or 0.0)
            if finalization_time > time.time():
                await price_db.run_in_thread(price_db.set_funds_hold, int(it["id"]), finalization_time)  # P2-17: async
                logger.info(
                    f"[FUNDS-HOLD] {it['hash_name']}: ${sell_price:.2f} frozen "
                    f"until {time.ctime(finalization_time)} (Trade Protection)"
                )
            # Buy price 0 = the owner's own item sold by hand: its revenue is not a profit of
            # the bot, and counting it lifted the daily loss limit
            bought_by_bot = float(it["buy_price"] or 0) > 0
            profit = sell_price - float(it["buy_price"]) - fee if bought_by_bot else 0.0
            logger.info(
                f"[SELL] {it['hash_name']} | "
                f"Buy: ${it['buy_price']:.2f} → Sell: ${sell_price:.2f} "
                f"| PnL: ${profit:+.2f}"
            )
            # v15.10 FIX: Store task reference to prevent GC before completion
            _task = asyncio.create_task(
                _get_notifier().sell(
                    title=it["hash_name"],
                    buy_price_usd=float(it["buy_price"] or 0),
                    sell_price_usd=sell_price,
                    profit_usd=profit,
                )
            )
            self._background_tasks = getattr(self, '_background_tasks', set())
            self._background_tasks.add(_task)
            _task.add_done_callback(self._background_tasks.discard)
            detected += 1
            if not bought_by_bot:
                continue
            # v12.5: record sell outcome in risk manager (positive PnL)
            if hasattr(self, "risk"):
                try:
                    self.risk.record_trade_outcome(
                        pnl_usd=profit,
                        trade_type="sell",
                        item_title=it["hash_name"],
                    )
                except Exception as e:
                    logger.debug(f"risk.record_trade_outcome (sell) failed: {e}")
            # v18.3: Record trade outcome for DynamicRiskManager Kelly statistics
            if not hasattr(self, '_dynamic_risk'):
                from src.risk.dynamic_manager import DynamicRiskManager
                self._dynamic_risk = DynamicRiskManager()
            try:
                self._dynamic_risk.record_trade(
                    won=profit > 0,
                    profit_usd=profit if profit > 0 else 0.0,
                    loss_usd=abs(profit) if profit < 0 else 0.0,
                )
            except Exception as e:
                logger.debug(f"dynamic_risk.record_trade failed: {e}")
            # v18.2: Record sell in persistent trade history
            try:
                from src.db.profit_tracker import db as profit_db
                result = profit_db.record_sell(
                    it["hash_name"], float(sell_price), fee_rate=fee / sell_price
                )
                if "error" not in result:
                    logger.info(
                        f"[TRADE-HISTORY] {it['hash_name']}: "
                        f"bought ${result['buy_price']:.2f} -> sold ${result['sell_price']:.2f} "
                        f"in {result['hold_days']:.1f}d (profit ${result['net_profit']:.2f})"
                    )
            except Exception as e:
                logger.debug(f"profit_tracker.record_sell failed: {e}")
        self._sales_checked = whole_list
        return detected

    async def _sync_sold_offers(self, game_id: str) -> int:
        """
        PROD: Look for items we DON'T have in local DB that recently
        sold on DMarket. This is for cases where the user manually
        sold something and the bot should still record it.
        Currently a no-op (we only track items the bot itself bought).
        Returns 0; kept for future extension.
        """
        return 0

    async def _prod_list_unlocked(self, items: list[Any], game_id: str) -> None:
        """
        PROD: Batch-list unlocked items on DMarket.

        Strategy:
        1. Group items by hash_name
        2. For each unique title, take the DMarket best_bid of this cycle (no request)
        3. List it only if the price keeps LIST_MIN_MARGIN_PCT after the sell and withdrawal fees
        4. Cap simultaneous listings to SELL_MAX_OPEN_LISTINGS
        5. Call create_sell_offers_batch in chunks of LIST_BATCH_SIZE
        6. Track success/failure per item
        """
        from src.core.target_sniping.resale_constants import (
            LIST_BATCH_SIZE,
            LIST_MIN_MARGIN_PCT,
            LIST_RETRY_SECONDS,
            SELL_MAX_OPEN_LISTINGS,
        )

        # Cap on already-listed count
        listed_count = len(await price_db.run_in_thread(price_db.get_virtual_inventory, "listed"))  # P2-17: async
        if listed_count >= SELL_MAX_OPEN_LISTINGS:
            logger.info(
                f"[RESALE] {listed_count} items already listed (cap {SELL_MAX_OPEN_LISTINGS}). "
                f"Skipping new listings this cycle."
            )
            return

        # Filter to items we can actually list (need dm_item_id).
        # sqlite3.Row doesn't have a .get() method, so we use dict-style
        # access with a None default via try/except for optional cols.
        def _row_get(row, col, default=None):
            try:
                val = row[col]
                return val if val is not None else default
            except (IndexError, KeyError):
                return default

        # row id -> when its refusal was first seen (in memory: a restart restarts the pause)
        refused_at: dict[int, float] = getattr(self, "_list_refused_at", {})
        self._list_refused_at = refused_at
        listable: list[Any] = []
        for it in items:
            dm_id = _row_get(it, "dm_item_id", "")
            if not dm_id:
                continue
            buy_price = _row_get(it, "buy_price", 0.0) or 0.0
            if buy_price <= 0:
                continue
            err = _row_get(it, "list_error", None)
            if err:
                # Retry after a pause: nothing clears list_error, so skipping every row that
                # has one kept the item unsold forever after a single refusal.
                row_id = int(it["id"])
                if clock.now_ts() - refused_at.setdefault(row_id, clock.now_ts()) < LIST_RETRY_SECONDS:
                    continue
                del refused_at[row_id]  # a new refusal starts a new pause
            listable.append(it)

        if not listable:
            return

        # Get reference prices from DMarket aggregated data (oracle removed)
        asks: dict[str, float] = {}
        agg = getattr(self, '_current_agg_prices', {})
        for it in listable:
            title = it["hash_name"]
            if title not in asks:
                price = agg.get(title, {}) or {}
                asks[title] = price.get("best_bid", 0.0)
                if price.get("bid_known") is False:
                    logger.info(f"[RESALE] {title}: buy orders not read, listing waits for the next cycle")
                    asks[title] = 0.0

        # Build payload: (row_id, dm_item_id, title, list_price, buy_price)
        payloads: list[tuple[int, str, str, float, float]] = []
        for it in listable:
            title = it["hash_name"]
            buy_price = float(it["buy_price"] or 0)
            cs_price = asks.get(title, 0.0)
            if cs_price <= buy_price:
                # Oracle says price <= what we paid; skip (no point listing)
                continue
            target_sell = _min_list_price(
                buy_price, LIST_MIN_MARGIN_PCT, get_total_fee_rate(title, cs_price)
            )
            if cs_price < target_sell:
                # Not enough margin after fees
                continue
            list_price = await calculate_list_price(title, buy_price, cs_price, target_sell, dom_cache=getattr(self, '_dom_cache', None))
            list_fee = get_total_fee_rate(title, list_price)
            if list_price + 0.01 < _min_list_price(buy_price, LIST_MIN_MARGIN_PCT, list_fee):
                continue  # the list price left the price range of the reduced fee
            payloads.append((int(it["id"]), it["dm_item_id"], title, list_price, buy_price))

        if not payloads:
            return

        # Respect the open-listings cap
        room = SELL_MAX_OPEN_LISTINGS - listed_count
        if len(payloads) > room:
            logger.info(
                f"[RESALE] Capping listings: {len(payloads)} candidates, "
                f"{room} room under cap"
            )
            payloads = payloads[:room]

        # Batch API call
        listed_ok = 0
        for chunk_start in range(0, len(payloads), LIST_BATCH_SIZE):
            chunk = payloads[chunk_start:chunk_start + LIST_BATCH_SIZE]
            batch_payload = [
                {"item_id": dm_id, "price_usd": lp}
                for (_row_id, dm_id, _title, lp, _bp) in chunk
            ]
            try:
                resp = await self.client.create_sell_offers_batch(game_id, batch_payload)
            except Exception as e:
                # An error before the request was sent, such as ValueError, still waits as a refusal does
                if _is_unknown_outcome(e) or (
                    isinstance(e, aiohttp.ClientResponseError) and not _is_definite_rejection(e)
                ):
                    dm_ids = [dm_id for (_row_id, dm_id, _title, _lp, _bp) in chunk]
                    logger.warning(
                        f"[RESALE] create_sell_offers_batch transient/unknown outcome ({type(e).__name__}: {e}): "
                        f"{len(chunk)} items ({dm_ids}) remain idle for next cycle retry",
                        exc_info=True,
                    )
                else:
                    logger.warning(f"[RESALE] create_sell_offers_batch failed: {e}", exc_info=True)
                    for row_id, _dm_id, _title, _lp, _bp in chunk:
                        await price_db.run_in_thread(
                            price_db.mark_list_failed, row_id, str(e)[:200]
                        )  # P2-17: async
                continue

            # DMarket returns 200 with `status: 'success'` or partial errors.
            # Map each item back by assetId (П.7) and update local DB.
            success_map, failed_map = _parse_batch_create_results(resp)
            transient_ids = _transient_failed_ids(resp)
            success_count = 0
            for row_id, dm_id, title, lp, bp in chunk:
                dm_id_key = str(dm_id).strip()
                if dm_id_key in failed_map:
                    err_msg = failed_map[dm_id_key][:200]
                    if dm_id_key in transient_ids:
                        logger.warning(
                            f"[LIST RETRY] {title}: transient failure ({err_msg}); will retry next cycle"
                        )
                    else:
                        await price_db.run_in_thread(
                            price_db.mark_list_failed, row_id, err_msg
                        )  # P2-17: async
                        logger.warning(f"[LIST FAIL] {title} @ ${lp:.2f}: {err_msg}")
                elif dm_id_key in success_map:
                    offer_id = success_map[dm_id_key]
                    await price_db.run_in_thread(price_db.mark_listed, row_id, offer_id, lp)  # P2-17: async
                    success_count += 1
                    listed_ok += 1
                    logger.info(
                        f"[LIST] {title} @ ${lp:.2f} (offerId={offer_id[:12]}...)"
                    )
                    # v15.10 FIX: Store task reference to prevent GC before completion
                    _task = asyncio.create_task(
                        _get_notifier().listed(title=title, buy_price_usd=bp, list_price_usd=lp)
                    )
                    self._background_tasks = getattr(self, '_background_tasks', set())
                    self._background_tasks.add(_task)
                    _task.add_done_callback(self._background_tasks.discard)
                else:
                    if isinstance(resp, dict) and resp.get("status") == "error":
                        err_msg = str(resp.get("message") or "error in API response")[:200]
                    else:
                        err_msg = "no offerId in response"
                    await price_db.run_in_thread(price_db.mark_list_failed, row_id, err_msg)  # P2-17: async
                    logger.warning(
                        f"[LIST FAIL] {title} @ ${lp:.2f}: {err_msg}"
                    )
            if success_count > 0:
                logger.info(
                    f"[RESALE] Batch listed {success_count}/{len(chunk)} item(s) "
                    f"(chunk {chunk_start // LIST_BATCH_SIZE + 1})"
                )

        if listed_ok > 0:
            logger.info(f"[RESALE] Total new listings this cycle: {listed_ok}")
