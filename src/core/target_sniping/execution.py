"""
execution.py — Instant-buy execution pipeline.

Mixin with the buy-execution logic (originally inline in run_cycle).
Mixed into `SnipingLoop` (see `core.py`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from tenacity import RetryError

from src.api.dmarket_api_client.retry_policy import _retry_if_not_processed
from src.config import Config
from src.core.target_sniping.execution_prepare import (
    _BatchPrepareMixin,
)
from src.core.target_sniping.execution_response import (
    _BuyResponseMixin,
)
from src.core.target_sniping.resale_results import _is_unknown_outcome
from src.db.price_history import price_db
from src.risk.dynamic_manager import DynamicRiskManager
from src.utils import clock

# P1-1: Lazy import

logger = logging.getLogger("SnipingBot")

def _get_notifier():
    """P1-1: Lazy import notifier to avoid core->telegram coupling at import time."""
    from src.telegram.notifier import notifier
    return notifier



async def _close_buy_intent(intent_id: int | None, status: str) -> None:
    """Closes the intent of a buy. A failed close is logged: after a restart the buy is then read as unknown."""
    if intent_id is None:
        return
    try:
        await price_db.run_in_thread(price_db.close_buy_intent, intent_id, status)
    except Exception as e:
        logger.error(
            f"[BUY] intent {intent_id} not closed as {status} ({type(e).__name__}); read as unknown after a restart"
        )


async def _recover_open_buy_intents(record_unanswered: Any) -> None:
    """A buy whose intent was written but never closed: the process stopped during its request.

    Idempotent. Rows that the stopped run had already written since the intent (answered path, or
    pending rows of the unknown path) are counted first, so a buy is never recorded twice. Only
    the purchases with no row yet are kept as pending, and the intent is then closed.

    record_unanswered: the bot's _record_unanswered_buys, which keeps the price paid as pending.
    """
    for intent in await price_db.run_in_thread(price_db.open_buy_intents):
        logger.error(f"[BUY] intent {intent['id']} was left open: the process stopped during a buy request")
        purchases = intent["purchases"]
        landed = await price_db.run_in_thread(
            price_db.count_buys_since,
            intent["created_at"],
            [p["title"] for p in purchases],
        )
        missing = []
        for p in purchases:
            if landed.get(p["title"], 0) > 0:
                landed[p["title"]] -= 1
            else:
                missing.append(p)
        if missing:
            await record_unanswered(missing, RuntimeError("the process stopped during the buy request"))
        await _close_buy_intent(intent["id"], "unknown" if missing else "answered")


class _ExecutionMixin(_BatchPrepareMixin, _BuyResponseMixin):
    """Instant-buy execution pipeline."""

    # These attributes are set on the instance by SnipingLoop.__init__
    client: Any  # DMarketAPIClient
    liquidity: Any  # LiquidityManager
    _failed_offer_ids: dict[str, float]
    _permanent_failures: set[str]
    _failure_counts: dict[str, int]
    _background_tasks: set[asyncio.Task[Any]]

    async def _simulate_network_latency(self, client_type: str = "dmarket") -> None: ...  # type: ignore[empty-body]
    def _maybe_inject_error(self, method_name: str) -> None: ...  # type: ignore[empty-body]
    def _simulate_competition(self, margin: float) -> bool: ...  # type: ignore[empty-body]

    async def _execute_instant_buys(
        self,
        *,
        instant_buys: list[dict[str, Any]],
        current_balance: float,
        game_id: str = "",
        total_cash_usd: float | None = None,
    ) -> float:
        """Execute a batch of instant buys. Returns the money spent: only the buys that went through.

        ``current_balance`` is spendable cash (already net of BALANCE_RESERVE_USD);
        ``total_cash_usd`` is the full cash balance used for equity/drawdown. When it
        is None, ``current_balance`` is used for both (legacy behaviour).
        """
        if not instant_buys:
            return 0.0

        verified_buys, available_balance = await self._prepare_execution_batch(
            instant_buys=instant_buys,
            current_balance=current_balance,
            game_id=game_id,
            total_cash_usd=total_cash_usd,
        )
        if not verified_buys:
            return 0.0

        await self._simulate_network_latency()
        self._maybe_inject_error("buy_items")
        buy_payloads = [item["buy_offer"] for item in verified_buys]
        intent_id: int | None = None
        if not Config.DRY_RUN:
            # Покупки, чей исход остался неизвестным после остановки процесса, сначала становятся
            # ожидающими. Если намерение не записалось, покупка не отправляется.
            await _recover_open_buy_intents(self._record_unanswered_buys)
            intent_id = await price_db.run_in_thread(price_db.record_buy_intent, verified_buys)
        # BUG-12 FIX: Catch CircuitOpenError — circuit breaker blocked the request
        try:
            buy_response = await self.client.buy_items(buy_payloads)
        except Exception as e:
            if "CircuitOpen" in type(e).__name__:
                logger.warning("[CB] Buy blocked by circuit breaker — skipping cycle")
                await _close_buy_intent(intent_id, "refused")
                return 0.0
            # RetryError: a buy is retried only when the server certainly did not process it
            not_processed = isinstance(e, RetryError) or _retry_if_not_processed(e)
            if not Config.DRY_RUN and _is_unknown_outcome(e) and not not_processed:
                await self._record_unanswered_buys(verified_buys, e)
                await _close_buy_intent(intent_id, "unknown")
            else:
                await _close_buy_intent(intent_id, "refused")
            raise
        try:
            successful_offer_ids, bought_items = self._parse_buy_response(buy_response, verified_buys)
        except Exception as e:
            # Ответ пришёл, но не разобран: покупка могла пройти, значит учитываем её как ожидающую
            if intent_id is not None:
                await self._record_unanswered_buys(verified_buys, e)
            await _close_buy_intent(intent_id, "unknown")
            raise
        try:
            balance_before_buys = available_balance

            is_dry = Config.DRY_RUN
            _existing_held_all = await price_db.run_in_thread(price_db.get_virtual_inventory, "idle")

            for item_data in verified_buys:
                title = item_data["title"]
                item_id = item_data["item_id"]
                base_price = item_data["base_price"]
                list_price = item_data["list_price"]
                is_rare = item_data.get("is_rare", False)
                # v15.10: Use actual buy→sell spread, not bid-ask (which is negative)
                item_margin = (
                    (list_price - base_price) / base_price
                    if base_price > 0
                    else 0.0
                )

                new_dm_item_id = ""
                # FIX: Match by offerId (unique) instead of title (can have duplicates)
                for bi in bought_items:
                    if bi.get("offerId") == item_data.get("buy_offer", {}).get("offerId") and bi.get("itemId"):
                        new_dm_item_id = bi["itemId"]
                        break
                # Fallback: match by title if offerId not available
                if not new_dm_item_id:
                    for bi in bought_items:
                        if bi["title"] == title and bi.get("itemId"):
                            new_dm_item_id = bi["itemId"]
                            break
                await self._check_post_buy_advisory(title, base_price, _existing_held_all)
                if is_dry:
                    should_continue = await self._simulate_dry_run_execution(
                        item_data, title, base_price, list_price, item_id,
                        is_rare, item_margin, game_id, available_balance, new_dm_item_id
                    )
                    if not should_continue:
                        continue
                available_balance = await self._record_execution_outcome(
                    is_dry, item_data, successful_offer_ids, item_id, title,
                    base_price, new_dm_item_id, is_rare, game_id, available_balance, list_price
                )
            return balance_before_buys - available_balance
        finally:
            # Ответ получен и разобран: покупка либо записана, либо явно отброшена. Строку намерения
            # не оставляем открытой, иначе после перезапуска покупка посчиталась бы дважды.
            await _close_buy_intent(intent_id, "answered")

    
    async def _record_unanswered_buys(self, sent: list[dict[str, Any]], error: Exception) -> None:
        """The request may have gone through: keep the price paid until the inventory answers.

        The rows stay 'pending' until _sync_real_inventory sees the item. Without them a bought
        item would enter the inventory with an unknown price and never be sold.
        """
        names = ", ".join(f"{d['title']} (${d['base_price']:.2f})" for d in sent)
        logger.error(f"[BUY] No answer ({type(error).__name__}), the outcome is unknown: {names}")
        for item_data in sent:
            await price_db.run_in_thread(
                price_db.add_virtual_item, item_data["title"], item_data["base_price"],
                Config.TRADE_LOCK_HOURS, item_data.get("is_rare", False), status="pending",
                offer_attr_id=str(item_data.get("offer_attr_id") or ""),
            )
            # Count it as spent and never send the same offer again in this run
            self.liquidity.record_spend(item_data["base_price"])
            self._permanent_failures.add(item_data["item_id"])
        task = asyncio.create_task(
            _get_notifier().custom(
                f"DMarket не ответил на покупку: {names}. Проверьте инвентарь и баланс.",
                severity="warning",
            )
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _simulate_dry_run_execution(
        self,
        item_data: dict,
        title: str,
        base_price: float,
        list_price: float,
        item_id: str,
        is_rare: bool,
        item_margin: float,
        game_id: str,
        available_balance: float,
        new_dm_item_id: str
    ) -> bool:
        if not self._simulate_competition(item_margin):
            logger.warning(
                f"[SIM] COMPETITION! {title} was sniped by another bot first."
            )
            return False

        if hasattr(self, "risk"):
            # Buying moves cash into inventory at cost: total equity for the batch is
            # unchanged, so the batch equity (not the decremented cash) drives drawdown.
            batch_equity = getattr(self, "_batch_equity_usd", None)
            risk_check = self.risk.pre_trade_check(
                proposed_size_usd=base_price,
                current_equity_usd=batch_equity if batch_equity is not None else available_balance,
                game_id=game_id,
                item_title=title,
                available_cash_usd=available_balance if batch_equity is not None else None,
                best_bid=float(item_data.get("best_bid") or 0.0),
                best_ask=float(item_data.get("best_ask") or 0.0),
            )
            if not risk_check.allowed:
                logger.warning(
                    f"[RISK] BLOCKED {title} @ ${base_price:.2f}: {risk_check.reason}"
                )
                with contextlib.suppress(Exception):
                    await price_db.run_in_thread(
                        price_db.record_risk_event,
                        "pre_trade_block",
                        "warning",
                        f"{title} @ ${base_price:.2f}: {risk_check.reason}",
                    )
                return False

        if not hasattr(self, '_dynamic_risk'):
            self._dynamic_risk = DynamicRiskManager()
            try:
                from src.db.profit_tracker import db as profit_db
                recent_trades = await asyncio.to_thread(profit_db.get_recent_trades, days=30)
                if recent_trades:
                    for t in recent_trades:
                        net = t.get("net_profit", 0) or 0
                        self._dynamic_risk.record_trade(
                            won=net > 0,
                            profit_usd=net if net > 0 else 0.0,
                            loss_usd=abs(net) if net < 0 else 0.0,
                        )
                    logger.info(
                        f"[KELLY-WARMUP] Loaded {len(recent_trades)} historical trades: "
                        f"win_rate={self._dynamic_risk.win_rate:.2f}, "
                        f"wl_ratio={self._dynamic_risk.win_loss_ratio:.2f}"
                    )
            except Exception as e:
                logger.warning(f"[KELLY-WARMUP] Failed to load history: {e}")
                
        drawdown_pct = 0.0
        if hasattr(self, 'risk'):
            equity = getattr(self.risk, '_current_equity', available_balance) or available_balance
            peak = getattr(self.risk, '_peak_equity', equity) or equity
            if peak > 0:
                drawdown_pct = max(0.0, (peak - equity) / peak)
                
        # Kelly is a share of the account. Applied to the item price it rejected every buy as
        # soon as the history turned profitable (10.00 * 0.23 < 10.00) and allowed losing ones.
        batch_equity = getattr(self, "_batch_equity_usd", None)
        trade_size_result = self._dynamic_risk.evaluate_trade_size(
            direction="BUY",
            original_amount=float(batch_equity if batch_equity is not None else available_balance),
            current_regime=0,
            hawkes_intensity=0.0,
            current_drawdown=drawdown_pct,
        )
        
        if trade_size_result is None:
            logger.warning(
                f"[DYNAMIC-RISK] BLOCKED {title} @ ${base_price:.2f}: "
                f"soft halt active (drawdown={drawdown_pct*100:.1f}%)"
            )
            with contextlib.suppress(Exception):
                await price_db.run_in_thread(
                    price_db.record_risk_event,
                    "dynamic_risk_block",
                    "warning",
                    f"{title} @ ${base_price:.2f}: soft halt drawdown={drawdown_pct*100:.1f}%",
                )
            return False
            
        if trade_size_result <= 0:
            logger.warning(
                f"[DYNAMIC-RISK] BLOCKED {title} @ ${base_price:.2f}: "
                f"trade_size=${trade_size_result:.2f} <= 0"
            )
            return False
            
        if trade_size_result < base_price:
            logger.info(
                f"[DYNAMIC-RISK] REJECT {title}: risk size ${trade_size_result:.2f} < item price ${base_price:.2f}"
            )
            return False

        await price_db.run_in_thread(
            price_db.add_virtual_item, title, base_price, Config.TRADE_LOCK_HOURS, is_rare, simulated=True
        )
        row = await price_db.run_in_thread(
            price_db.execute_and_fetchone,
            "SELECT id FROM virtual_inventory "
            "WHERE hash_name = ? AND status = 'idle' "
            "ORDER BY id DESC LIMIT 1",
            (title,),
        )
        if row and new_dm_item_id:
            await price_db.run_in_thread(price_db.attach_dm_item_id, int(row["id"]), new_dm_item_id)
        if is_rare and row:
            await price_db.run_in_thread(price_db.mark_exclusive, int(row["id"]))

        vwap_raw = await price_db.run_in_thread(price_db.calculate_vwap, title)
        vwap = float(vwap_raw) if isinstance(vwap_raw, (int, float)) else 0.0
        logger.info(
            f"[SIM] SNIPED! {title} @ ${base_price} → list ${list_price} "
            f"(spread: {item_data.get('best_ask', 0)-item_data.get('best_bid', 0):.2f}, "
            f"VWAP: ${vwap:.2f}, rare={is_rare})"
        )
        
        await price_db.run_in_thread(
            price_db.update_asset_status,
            item_id,
            title,
            "trade_protected",
            clock.now_ts() + Config.TRADE_LOCK_HOURS * 3600,
        )
        
        if hasattr(self, "risk"):
            self.risk.record_trade_outcome(
                pnl_usd=-base_price,
                trade_type="buy",
                item_title=title,
            )
            
        task = asyncio.create_task(
            _get_notifier().buy(
                title=title,
                price_usd=base_price,
                expected_sell_usd=list_price,
                strategy=item_data.get("strategy", "intra_spread"),
            )
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return True
    
    async def _record_execution_outcome(
        self,
        is_dry: bool,
        item_data: dict,
        successful_offer_ids: set,
        item_id: str,
        title: str,
        base_price: float,
        new_dm_item_id: str,
        is_rare: bool,
        game_id: str,
        available_balance: float,
        list_price: float
    ) -> float:
        if is_dry or item_data["buy_offer"].get("offerId") in successful_offer_ids:
            await price_db.run_in_thread(price_db.record_placed_target, item_id, title, base_price)
            if not is_dry:
                await price_db.run_in_thread(
                    price_db.add_virtual_item, title, base_price, Config.TRADE_LOCK_HOURS, is_rare,
                    offer_attr_id=str(item_data.get("offer_attr_id") or ""),
                )
            # The money is already spent: always count it. The limit itself is checked before
            # the buy, in _prepare_execution_batch.
            self.liquidity.record_spend(base_price)

            # Both modes: without the buy, PROD sales had "no matching buy" and no trade history
            try:
                from src.db.profit_tracker import db as profit_db
                await asyncio.to_thread(profit_db.record_buy, title, float(base_price), offer_id=item_id)
            except Exception as e:
                logger.warning(f"profit_tracker.record_buy failed: {e}")

            if not is_dry and hasattr(self, "risk"):
                self.risk.record_trade_outcome(
                    pnl_usd=-base_price,
                    trade_type="buy",
                    item_title=title,
                )
                
            available_balance -= base_price
            
            if not is_dry and new_dm_item_id:
                row = await price_db.run_in_thread(
                    price_db.execute_and_fetchone,
                    "SELECT id FROM virtual_inventory "
                    "WHERE hash_name = ? AND status = 'idle' "
                    "AND (dm_item_id IS NULL OR dm_item_id = '') "
                    "ORDER BY id DESC LIMIT 1",
                    (title,),
                )
                if row:
                    await price_db.run_in_thread(price_db.attach_dm_item_id, int(row["id"]), new_dm_item_id)
                    
            if not is_dry:
                await price_db.run_in_thread(
                    price_db.update_asset_status,
                    item_id, title, "trade_protected",
                    clock.now_ts() + Config.TRADE_LOCK_HOURS * 3600,
                )
                
            if not is_dry:
                task = asyncio.create_task(
                    _get_notifier().buy(
                        title=title,
                        price_usd=base_price,
                        expected_sell_usd=list_price,
                        strategy=item_data.get("strategy", "intra_spread"),
                    )
                )
                self._background_tasks.add(task)
                task.add_done_callback(self._background_tasks.discard)
        else:
            logger.info(
                f"Skipping local record for {title!r} — buy did not succeed"
            )
            
        return available_balance
