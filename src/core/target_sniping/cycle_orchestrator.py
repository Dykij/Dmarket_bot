"""
cycle_orchestrator.py — Pipeline stage extraction from SnipingLoop.run_cycle().

Decomposes the monolithic run_cycle() into discrete, testable stages:
    1. _stage_prepare       — counters, balance, oracle init
    2. _stage_scan          — aggregated prices + secondary scans
    3. _stage_prefetch      — bulk fees, sales cache, pump detection
    4. _stage_evaluate      — parallel candidate evaluation
    5. _stage_execute       — instant buys + limit orders
    6. _stage_postprocess   — resale, repricing, telemetry

Each stage receives a CycleContext and returns an updated one.
This file is a mixin — mixed into SnipingLoop.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from src.config import Config
from src.core.target_sniping.item_utils import get_item_title
from src.db.price_history import price_db
from src.utils import clock

logger = logging.getLogger("SnipingBot")


@dataclass
class CycleContext:
    """Shared state passed between pipeline stages."""
    game_id: str = ""
    current_balance: float = 0.0
    effective_balance: float = 0.0
    # Cash + open inventory at cost; None if it could not be read (legacy risk input).
    current_equity: float | None = None
    dynamic_max_price: float = 0.0
    agg_prices: dict[str, Any] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)
    bulk_fees: dict[str, float] = field(default_factory=dict)
    current_margin: float = 0.0
    instant_buys: list[dict[str, Any]] = field(default_factory=list)
    is_fresh_cycle: bool = False
    cursor_key: str = ""
    # v15.2: Triple balance tracking
    balance_before: float = 0.0      # Balance before cycle starts
    balance_during: float = 0.0      # Balance before each buy (re-checked)
    balance_after: float = 0.0       # Balance after all sells complete
    total_spent: float = 0.0         # Total USD spent this cycle
    total_earned: float = 0.0        # Total USD earned this cycle (from sells)


class CycleOrchestrator:
    """Pipeline stage extraction mixin for SnipingLoop."""

    # Type stubs for attributes from SnipingLoop
    client: Any
    deep_scan_counter: int
    reprice_counter: int
    empty_page_count: int
    pump_detector: Any
    risk: Any
    self_reflection: Any
    _prev_agg_prices: dict[str, Any]
    _sales_cache: dict[str, Any]

    @staticmethod
    def _is_fresh_order(item: dict[str, Any], now: float, max_age_sec: float) -> bool:
        """Check if an order is fresh (created within max_age_sec).

        v17.5: Time-based order filter using createdAt field from DMarket API.
        Returns True if the order is fresh or if createdAt is missing (safe default).
        """
        created = item.get("createdAt", 0)
        if isinstance(created, str):
            try:
                import datetime
                created = datetime.datetime.fromisoformat(
                    created.replace("Z", "+00:00")
                ).timestamp()
            except (ValueError, AttributeError):
                return True  # Can't parse — assume fresh
        if not isinstance(created, (int, float)) or created <= 0:
            return True  # No timestamp — assume fresh
        age_sec = now - created
        return age_sec <= max_age_sec

    async def _stage_prepare(self, ctx: CycleContext) -> CycleContext:
        """Stage 1: Prepare cycle — counters, balance."""
        from src.utils.health_server import health_state

        try:
            health_state.mark_cycle(0.0, 0.0, 0.0)
        except Exception as e:
            logger.debug(f"[HEALTH] mark_cycle failed: {e}")

        self.deep_scan_counter += 1
        self.reprice_counter += 1
        ctx.is_fresh_cycle = self.deep_scan_counter % 5 == 0
        ctx.cursor_key = f"dmarket_cursor_{ctx.game_id}"

        if self.deep_scan_counter % 20 == 0:
            await self._sync_inventory_statuses(ctx.game_id)

        ctx.current_balance = await self.client.get_real_balance()
        ctx.balance_before = ctx.current_balance
        ctx.effective_balance = max(0.0, ctx.current_balance - Config.BALANCE_RESERVE_USD)
        # Total equity for pre-trade drawdown checks: full cash (reserve included) +
        # open inventory at cost. Cash alone would turn every buy into a "drawdown".
        try:
            equity_now = await price_db.run_in_thread(price_db.get_total_equity, ctx.current_balance)
            ctx.current_equity = float(equity_now["total"]) if isinstance(equity_now, dict) else None
        except Exception as e:
            logger.warning(f"[EQUITY] cycle equity read failed: {e}")
            ctx.current_equity = None
        ctx.dynamic_max_price = max(
            Config.MAX_SNIPING_PRICE_FLOOR,
            ctx.effective_balance * Config.MAX_SNIPING_PRICE_BALANCE_FRACTION,
        )
        import os
        if os.getenv("MAX_SNIPING_PRICE_USD"):
            ctx.dynamic_max_price = Config.MAX_SNIPING_PRICE_USD
        ctx.dynamic_max_price = min(ctx.dynamic_max_price, ctx.effective_balance)

        return ctx
    async def _fetch_and_set_aggregated_prices(self, ctx: CycleContext) -> bool:
        try:
            ctx.agg_prices = await self.client.get_aggregated_prices(
                ctx.game_id, titles=Config.TRACKED_TITLES
            )
        except Exception:
            ctx.agg_prices = {}
        self._current_agg_prices = ctx.agg_prices
        await CycleOrchestrator._maybe_record_price_history(self, ctx)
        return bool(ctx.agg_prices)

    async def _maybe_record_price_history(self, ctx: CycleContext) -> None:
        if Config.PRICE_HISTORY_RECORDING_ENABLED is not True or not ctx.agg_prices:
            return
        now = clock.now_ts()
        last_ts = getattr(self, "_last_price_history_ts", 0.0)
        if now - last_ts < Config.PRICE_HISTORY_RECORD_INTERVAL_SEC:
            return
        rows = [
            (title, float(ask), "dmarket")
            for title, data in ctx.agg_prices.items()
            if isinstance(data, dict)
            and isinstance((ask := data.get("best_ask")), (int, float))
            and not isinstance(ask, bool)
            and ask > 0
        ]
        if not rows:
            return
        try:
            await price_db.run_in_thread(price_db.record_prices_batch, rows)
            self._last_price_history_ts = now
        except Exception as e:
            logger.warning(f"[PRICE_HISTORY] Failed to record batch: {e}")

    async def _log_obi_ofi_metrics(self, ctx: CycleContext) -> None:
        if not Config.DEMAND_STRATEGY_ENABLED:
            return
        try:
            from src.analysis.microstructure.obi import normalized_obi, ofi as ofi_func
            import json as _json
            if not hasattr(self, '_obi_cache'):
                self._obi_cache = {}
            for title, data in ctx.agg_prices.items():
                ask_count = int(data.get("ask_count", 0) or 0)
                bid_count = int(data.get("bid_count", 0) or 0)
                if ask_count < 1 or bid_count < 1:
                    continue
                if (ask_count + bid_count) < Config.MIN_BID_ASK_COUNT:
                    continue
                best_bid = float(data.get("best_bid", 0) or 0)
                best_ask = float(data.get("best_ask", 0) or 0)
                if best_bid <= 0 or best_ask <= 0:
                    continue
                _obi_norm = normalized_obi(bid_count, ask_count)
                _prev_obi = self._obi_cache.get(title, 0.0)
                _ofi_val = ofi_func(_obi_norm, _prev_obi)
                self._obi_cache[title] = _obi_norm
                if len(self._obi_cache) > 500:
                    keys = list(self._obi_cache.keys())
                    for k in keys[:len(keys)//2]:
                        del self._obi_cache[k]
                _scan_details = _json.dumps({
                    "obi_norm": _obi_norm,
                    "ofi": _ofi_val,
                    "bid_count": bid_count,
                    "ask_count": ask_count,
                    "best_bid": best_bid,
                    "best_ask": best_ask,
                })
                await price_db.run_in_thread(
                    price_db.log_decision,
                    title, "scanned",
                    f"obi={_obi_norm:.3f} ofi={_ofi_val:+.3f} bid={bid_count} ask={ask_count}",
                    _scan_details,
                )
        except Exception as e:
            logger.debug(f"[OBI/OFI] early logging failed: {e}")

    async def _check_capital_velocity_gate(self, ctx: CycleContext) -> bool:
        if Config.CAPITAL_VELOCITY_ENABLED and ctx.effective_balance > 0:
            try:
                weekly_sales = await price_db.run_in_thread(price_db.get_virtual_inventory_weekly_sales)
                locked_value = await price_db.run_in_thread(price_db.get_virtual_inventory_locked_value)
                if weekly_sales > 0 or locked_value > 0:
                    avg_balance = float(await price_db.run_in_thread(price_db.get_state, "avg_balance") or str(ctx.effective_balance))
                    velocity = weekly_sales / max(avg_balance, 0.01)
                    if velocity < Config.CAPITAL_VELOCITY_MIN:
                        logger.info(f"[VELOCITY] {velocity:.2f}x < {Config.CAPITAL_VELOCITY_MIN}x. Skipping.")
                        return False
            except Exception as e:
                logger.debug(f"[VELOCITY] check failed: {e}")
        return True

    async def _fetch_primary_cheapest_listings(self, ctx: CycleContext) -> None:
        top_titles = sorted(
            ctx.agg_prices.keys(),
            key=lambda t: (ctx.agg_prices[t].get("best_ask", 0) or 0),
        )[:Config.MAX_SCAN_TITLES]
        ctx.items = await self._fetch_cheapest_listings(ctx.game_id, top_titles)

    def _apply_age_filter(self, ctx: CycleContext) -> None:
        if Config.AGE_FILTER_ENABLED and ctx.items:
            now = clock.now_ts()
            max_age_sec = Config.AGE_FILTER_HOURS * 3600
            before_count = len(ctx.items)
            ctx.items = [
                it for it in ctx.items
                if self._is_fresh_order(it, now, max_age_sec)
            ]
            filtered = before_count - len(ctx.items)
            if filtered > 0:
                logger.debug(f"[AGE-FILTER] Removed {filtered} stale orders (>{Config.AGE_FILTER_HOURS:.0f}h)")

    # NOTE: helpers below are called via ClassName.method(self, ctx), not self.method(ctx).
    # Existing tests (test_cycle_orchestrator.py, test_obi_ofi_pipeline.py) invoke this
    # method as CycleOrchestrator._stage_scan(orch, ctx) where orch = MagicMock() —
    # a bare, unspecced mock. self.method(ctx) on such an instance auto-generates a
    # fresh synchronous MagicMock attribute instead of resolving the real class method,
    # which breaks awaiting. See docs/MEMORY.md 2026-09-23.
    async def _stage_scan(self, ctx: CycleContext) -> CycleContext:
        """Stage 2: Market scan — aggregated prices + secondary scans."""
        cursor = "" if ctx.is_fresh_cycle else (await price_db.run_in_thread(price_db.get_state, ctx.cursor_key) or "")

        if not await CycleOrchestrator._fetch_and_set_aggregated_prices(self, ctx):
            return ctx

        # v17.8: Early OBI/OFI logging for ALL scanned items (before velocity gate)
        await CycleOrchestrator._log_obi_ofi_metrics(self, ctx)

        # Capital velocity check (AFTER agg_prices fetch and OBI/OFI logging)
        if not await CycleOrchestrator._check_capital_velocity_gate(self, ctx):
            return ctx

        if not ctx.agg_prices:
            return ctx

        # Cheapest listings
        await CycleOrchestrator._fetch_primary_cheapest_listings(self, ctx)

        # v17.5: Time-based order filter — remove stale orders
        CycleOrchestrator._apply_age_filter(self, ctx)

        # Secondary scans (float, price-range, low-fee)
        ctx.items = await self._run_secondary_scans(ctx, cursor)
        return ctx

    async def _run_secondary_scans(self, ctx: CycleContext, cursor: str) -> list[dict[str, Any]]:
        """Run float/phase, price-range, and low-fee secondary scans."""
        items = list(ctx.items)
        # v2 uses "offerId", v1 uses "itemId"
        seen = {
            it.get("offerId", "") or it.get("itemId", "")
            for it in items
            if it.get("offerId") or it.get("itemId")
        }

        # Float/phase scan (every 5 cycles)
        if self.deep_scan_counter % 5 == 0:
            try:
                top_titles = [get_item_title(it) for it in items[:50]]
                fp_items = await self._fetch_float_filtered_listings(ctx.game_id, top_titles)
                for cand in fp_items:
                    cid = cand.get("offerId", "") or cand.get("itemId", "")
                    if cid and cid not in seen:
                        seen.add(cid)
                        items.append(cand)
            except Exception as e:
                logger.debug(f"[FLOAT] scan failed: {e}")

        # Price-range scan
        if Config.PRICE_RANGE_SCAN_ENABLED and self.deep_scan_counter % Config.PRICE_RANGE_CYCLE_INTERVAL == 0:
            try:
                pr_items = await self._fetch_price_range_listings(
                    game_id=ctx.game_id,
                    min_usd=Config.PRICE_RANGE_MIN_USD,
                    max_usd=min(Config.PRICE_RANGE_MAX_USD, ctx.dynamic_max_price),
                )
                for cand in pr_items:
                    cid = cand.get("offerId", "") or cand.get("itemId", "")
                    if cid and cid not in seen:
                        seen.add(cid)
                        items.append(cand)
            except Exception as e:
                logger.debug(f"[PRICE-RANGE] scan failed: {e}")

        # Low-fee scan
        try:
            lf_items = await self._fetch_low_fee_listings(ctx.game_id, max_titles=Config.LOW_FEE_ITEMS_SCAN_LIMIT)
            for cand in lf_items:
                cid = cand.get("offerId", "") or cand.get("itemId", "")
                if cid and cid not in seen:
                    seen.add(cid)
                    items.append(cand)
        except Exception as e:
            logger.debug(f"[LOW-FEE] scan failed: {e}")

        return items

    async def _stage_prefetch(self, ctx: CycleContext) -> CycleContext:
        """Stage 3: Pre-fetch bulk fees, sales cache, pump detection."""
        # Bulk fees
        candidate_ids = [
            (it.get("offerId", "") or it.get("itemId", ""))
            for it in ctx.items
            if (it.get("offerId") or it.get("itemId"))
            and int(it.get("priceCents", 0) or it.get("price", {}).get("USD", 0)) > 0
        ]
        if candidate_ids:
            try:
                ctx.bulk_fees = await self.client.get_item_fee_bulk(ctx.game_id, candidate_ids)
            except Exception:
                ctx.bulk_fees = {}

        # Pump detection
        if self.pump_detector is not None:
            for title, agg in ctx.agg_prices.items():
                best_ask = agg.get("best_ask", 0.0) or 0.0
                if best_ask > 0:
                    self.pump_detector.check_price(title, best_ask)

        # Sales cache for CVD/VPIN
        if Config.CVD_ENABLED or Config.VWAP_FILTER_ENABLED or Config.VPIN_ENABLED:
            self._sales_cache = {}
            for t in list(ctx.agg_prices.keys())[:Config.CVD_WINDOW_ITEMS]:
                try:
                    sales = await self.client.get_last_sales(ctx.game_id, t, days=7, limit=20)
                    if sales:
                        self._sales_cache[t] = sales
                        await price_db.run_in_thread(price_db.save_trades_batch, t, sales)
                except Exception as e:
                    logger.warning(f"[SALES-CACHE] {t}: fetch/save failed: {e}")

        ctx.current_margin = await self.get_min_profit_margin()
        return ctx

    async def _stage_evaluate(self, ctx: CycleContext) -> CycleContext:
        """Stage 4: Parallel candidate evaluation."""
        from src.core.target_sniping.ranking import rank_candidates_by_spread

        max_price_cap = min(ctx.effective_balance, ctx.dynamic_max_price)
        ranked = rank_candidates_by_spread(ctx.items, ctx.agg_prices, max_price_usd=max_price_cap)
        if ranked:
            try:
                ctx.items.sort(key=lambda it: next(
                    (i for i, (t, _) in enumerate(ranked) if t == get_item_title(it)),
                    len(ranked)
                ))
            except (ValueError, TypeError):
                pass  # ranked format unexpected, skip sorting

        raw_inv = await price_db.run_in_thread(price_db.get_virtual_inventory, status="idle", only_unlocked=False)
        sat_counts: dict[str, int] = {}
        for inv in raw_inv:
            hn = inv["hash_name"]
            sat_counts[hn] = sat_counts.get(hn, 0) + 1

        candidates = [
            it for it in ctx.items
            if get_item_title(it)
            and (it.get("offerId") or it.get("itemId"))
        ]

        # v17.8: Demand strategy — ALWAYS evaluate on agg_prices to find
        # demand-based candidates, even if market items are filtered by time.
        # This ensures demand strategy sees ALL 100 aggregated items, not just
        # the 24-40 that pass the 72h time filter.
        if not candidates:
            return ctx

        sem = asyncio.Semaphore(10)

        async def _eval(item):
            async with sem:
                return await self._evaluate_candidate(
                    item=item, game_id=ctx.game_id,
                    agg_prices=ctx.agg_prices, bulk_fees=ctx.bulk_fees,
                    current_margin=ctx.current_margin,
                    current_balance=ctx.current_balance,
                    effective_balance=ctx.effective_balance,
                    dynamic_max_price=ctx.dynamic_max_price,
                    saturation_counts=sat_counts,
                    current_equity=ctx.current_equity,
                )

        results = await asyncio.gather(*[_eval(it) for it in candidates], return_exceptions=True)
        for r in results:
            if isinstance(r, dict) and r.get("buy_offer"):
                ctx.instant_buys.append(r)
            elif isinstance(r, Exception):
                logger.debug(f"[EVAL] candidate failed: {r}")

        return ctx

    async def _stage_execute(self, ctx: CycleContext) -> CycleContext:
        """Stage 5: Execute instant buys with balance re-check before each."""
        if not ctx.instant_buys:
            return ctx

        logger.info(f"[EXECUTE] {len(ctx.instant_buys)} candidates to buy")
        # v15.2: Re-check balance before execution batch
        ctx.balance_during = await self.client.get_real_balance()
        effective_now = max(0.0, ctx.balance_during - Config.BALANCE_RESERVE_USD)

        try:
            await self._execute_instant_buys(
                instant_buys=ctx.instant_buys,
                current_balance=effective_now,
                game_id=ctx.game_id,
                total_cash_usd=ctx.balance_during,
            )
            ctx.total_spent += sum(b.get("base_price", 0.0) for b in ctx.instant_buys)
        except Exception as e:
            logger.warning(f"[EXECUTE] instant buys failed: {e}")

        return ctx

    async def _stage_postprocess(self, ctx: CycleContext) -> None:
        """Stage 6: Post-cycle — resale, repricing, balance check, telemetry."""
        # Resale
        if self.deep_scan_counter % self.resale_cycle_limit == 0:
            try:
                await self.auto_resale(ctx.game_id)
            except Exception as e:
                logger.debug(f"[RESALE] failed: {e}")

        # Repricing
        if self.reprice_counter % 60 == 0:
            try:
                await self.reprice_unsold_offers(ctx.game_id)
            except Exception as e:
                logger.debug(f"[REPRICE] failed: {e}")

        # v15.2: Balance check AFTER sells
        try:
            ctx.balance_after = await self.client.get_real_balance()
            ctx.total_earned = max(0.0, ctx.balance_after - ctx.balance_before + ctx.total_spent)

            if ctx.total_spent > 0 or ctx.total_earned > 0:
                logger.info(
                    f"[BALANCE] Before: ${ctx.balance_before:.2f} | "
                    f"Spent: ${ctx.total_spent:.2f} | "
                    f"Earned: ${ctx.total_earned:.2f} | "
                    f"After: ${ctx.balance_after:.2f} | "
                    f"Net: ${ctx.total_earned - ctx.total_spent:+.2f}"
                )
        except Exception as e:
            logger.debug(f"[BALANCE] post-sell check failed: {e}")

        # P1g: Update equity at end of cycle for accurate drawdown calculation.
        # Same definition as the pre-trade gates (filter/execution): cash + cost basis
        # of non-sold inventory (price_db.get_total_equity). Mixing a best_bid valuation
        # here with cost basis in the gates produced false drawdowns.
        try:
            if hasattr(self, 'risk') and hasattr(self.risk, '_update_equity'):
                equity_end = await price_db.run_in_thread(price_db.get_total_equity, ctx.balance_after)
                self.risk._update_equity(float(equity_end["total"]))
        except Exception as e:
            logger.debug(f"[EQUITY] update failed: {e}")

        # Telemetry
        try:
            risk_state = self.risk.get_state()
            logger.info(
                f"[CYCLE] balance=${ctx.current_balance:.2f} "
                f"effective=${ctx.effective_balance:.2f} "
                f"items={len(ctx.items)} "
                f"buys={len(ctx.instant_buys)} "
                f"drawdown={risk_state.current_drawdown_pct:.1f}%"
            )
            # v16.3: Store stats for TelegramReporter
            self._last_balance = ctx.current_balance
            self._last_listings = len(ctx.items)
            self._last_candidates = len(ctx.instant_buys)
            self._last_drawdown = risk_state.current_drawdown_pct
            self._last_429 = getattr(self.client, '_429_count', 0)
        except Exception:
            pass
