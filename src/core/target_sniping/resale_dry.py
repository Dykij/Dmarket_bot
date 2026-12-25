"""
resale_dry.py — DRY-mode helpers for the resale pipeline (simulation only).

Mixed into SnipingLoop via _ResaleMixin (see resale.py).
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

from src.config import Config  # noqa: F401
from src.core.target_sniping.resale_constants import LIST_MIN_MARGIN_PCT
from src.core.target_sniping.resale_pricing import calculate_list_price
from src.core.target_sniping.resale_prod import _min_list_price
from src.db.price_history import price_db
from src.utils import clock
from src.utils.fee_utils import get_sell_fee_rate, get_total_fee_rate
# P1-1: Lazy import to break core→telegram layer coupling

logger = logging.getLogger("SnipingBot")


def _get_notifier():
    """P1-1: Lazy import notifier to avoid core→telegram coupling at import time."""
    from src.telegram.notifier import notifier
    return notifier


class _ResaleDryMixin:
    """Simulated resale — no real DMarket API calls."""

    client: Any

    async def _dry_simulate_sales(self) -> None:
        """DRY: Mark some `listed` items as sold (40% per cycle)."""
        listed = await price_db.run_in_thread(price_db.get_virtual_inventory, status="listed")
        if not listed:
            return
        for it in listed:
            if random.random() < 0.40:
                # Simulate the sale at the listed price minus the sell fee
                sell_price = round((it["sell_price"] or it["buy_price"] * 1.05), 2)
                fee = round(sell_price * get_sell_fee_rate(it["hash_name"], sell_price), 4)
                await price_db.run_in_thread(price_db.record_virtual_sale, int(it["id"]), sell_price, fee)
                # v13.1: Simulate TP funds hold (7 days)
                hold_until = clock.now_ts() + 7 * 24 * 3600
                await price_db.run_in_thread(price_db.set_funds_hold, int(it["id"]), hold_until)
                profit = sell_price - (it["buy_price"] or 0) - fee
                logger.info(
                    f"[SIM] SOLD! {it['hash_name']} | "
                    f"Buy: ${it['buy_price']:.2f} → Sell: ${sell_price:.2f} "
                    f"| PnL: ${profit:+.2f}"
                )
                # v12.5: notify + record in risk manager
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
                if hasattr(self, "risk"):
                    try:
                        self.risk.record_trade_outcome(
                            pnl_usd=profit,
                            trade_type="sell",
                            item_title=it["hash_name"],
                        )
                    except Exception as e:
                        logger.debug(f"risk.record_trade_outcome (sim sell) failed: {e}")

    async def _dry_list_unlocked(self, items: list[Any], game_id: str) -> None:
        """DRY: simulate listing with the same market price and minimum margin as PROD.

        2026-12-16: the price used to be buy_price * 1.05 * 0.97, which never looked at the
        market and lost ~3.2% after the 5% fee on every single item.
        """
        agg = getattr(self, "_current_agg_prices", {})
        for item in items:
            title = item["hash_name"]
            buy_price = float(item["buy_price"] or 0)
            price = agg.get(title) or {}
            if price.get("bid_known") is False:
                logger.info(f"[SIM] {title}: buy orders not read, listing waits for the next cycle")
                continue
            best_bid = float(price.get("best_bid") or 0)
            target_sell = _min_list_price(
                buy_price, LIST_MIN_MARGIN_PCT, get_total_fee_rate(title, best_bid)
            )
            if buy_price <= 0 or best_bid < target_sell:
                continue  # no market price, or it does not cover cost + margin + fee: hold
            list_price = await calculate_list_price(
                title, buy_price, best_bid, target_sell, dom_cache=getattr(self, "_dom_cache", None)
            )
            fee_rate = get_total_fee_rate(title, list_price)
            if list_price + 0.01 < _min_list_price(buy_price, LIST_MIN_MARGIN_PCT, fee_rate):
                continue  # the list price left the price range of the reduced fee
            await price_db.run_in_thread(price_db.mark_listed, int(item["id"]), f"sim-{int(clock.now_ts())}-{item['id']}", list_price)  # P2-17: async
            est_profit = round(list_price * (1 - fee_rate) - buy_price, 2)
            logger.info(
                f"[SIM] LISTED: {item['hash_name']} | "
                f"Buy: ${buy_price:.2f} → Listed: ${list_price:.2f} "
                f"| Est profit: ${est_profit:+.2f}"
            )
