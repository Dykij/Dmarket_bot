"""
scheduler.py — Main loop scheduler + helpers (v14.9).

Mixin with start() and _compute_scan_delay().
Mixed into `SnipingLoop` (see `core.py`).

v14.9 Improvements (based on PythonHub best practices):
- Structured concurrency with asyncio.TaskGroup
- Graceful shutdown with proper task cancellation
- Structured error context in ErrorReporter
- Clean resource lifecycle management
- Uses DMarket aggregated-prices best_bid as reference price
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import html
import logging
import os
import time
from pathlib import Path
from typing import Any

from src.config import Config
from src.core.cash import get_account_cash
from src.core.held_money import HeldMoney, account_equity
from src.core.daily_briefing import DailyBriefingScheduler
from src.core.target_sniping.cycle_watch import CycleWatch
from src.risk.dynamic_manager import DynamicRiskManager
from src.risk.error_reporter import ErrorReporter
from src.risk.fatal_errors import classify
from src.risk.risk_manager import BuyHalt
from src.utils.data_dir import get_data_dir

logger = logging.getLogger("SnipingBot")


def _retention_days(name: str, default: int, minimum: int = 7) -> int:
    """Срок хранения в днях из env; при ошибке значения берётся default, ниже minimum не опускается."""
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


_PRUNE_BATCH_ROWS = 1000
_HALT_KEY = "announced_buy_halt"  # scanning_state
_WATCH_EVERY_S = 30.0


async def _prune_in_batches(db: Any, cleanup: Any, *, days: int) -> int:
    """Delete old rows in short batches, releasing the DB lock between them.

    One big DELETE holds ``_db_lock`` until it ends, and every DB call of the trading cycle waits.
    """
    total = 0
    while True:
        deleted = await db.run_in_thread(cleanup, days=days, max_rows=_PRUNE_BATCH_ROWS)
        total += deleted
        if deleted < _PRUNE_BATCH_ROWS:
            break
        await asyncio.sleep(0.01)
    if total:
        logger.info(f"[DB] {cleanup.__name__}: removed {total} rows older than {days}d")
    return total


class _SchedulerMixin:
    async def recover_open_buy_intents(self) -> None:
        """Live start: settle the buys that a stopped run left open, before the first cycle."""
        from src.config import Config
        from src.core.target_sniping.execution import _recover_open_buy_intents

        if Config.DRY_RUN:
            return
        try:
            await _recover_open_buy_intents(self._record_unanswered_buys)  # type: ignore[attr-defined]
        except Exception as e:
            # Не прерываем старт: покупка всё равно не уйдёт без записанного намерения, а сверка повторится
            logger.error(f"[BUY] recovery of open buy intents failed ({type(e).__name__}); retried before the next buy")

    """Main async loop: start() and scan-delay computation."""

    # These attributes are set on the instance by SnipingLoop.__init__
    client: Any
    target_games: list
    running: bool
    briefing_scheduler: DailyBriefingScheduler | None
    deep_scan_counter: int
    empty_page_count: int
    risk: Any
    liquidity: Any
    self_reflection: Any
    pump_detector: Any
    _last_quota_warn: float
    # Reason of the halt the owner was told about, "" = none, None = not read from the DB yet
    _announced_halt: str | None = None
    cycle_watch: CycleWatch | None = None  # set by start()
    # Why the last cycle did no work, None = it worked. For errors that run_cycle does not raise
    _cycle_problem: str | None = None
    _announced_stale: bool = False

    async def run_cycle(self, game_id: str) -> None: ...

    async def start(self) -> None:
        self.running = True
        self.cycle_watch = watch = CycleWatch()
        logger.info(
            f"Starting DMarket Intra-Spread Loop {Config.BOT_VERSION} | Targets: {self.target_games}"
        )

        gc.set_threshold(700, 10, 5)  # More frequent gen2 GC (default: 700, 10, 10)
        # Покупки, которые прошлый запуск не закрыл, сверяются до первого цикла (live only)
        await self.recover_open_buy_intents()

        # v14.9: Use TaskGroup for structured concurrency
        # All background tasks managed in a single group for clean shutdown
        try:
            async with asyncio.TaskGroup() as tg:
                tg.create_task(self._run_maintenance_loop())
                tg.create_task(self._run_cycle_watch())
                # Launch daily briefing scheduler
                try:
                    self.briefing_scheduler = DailyBriefingScheduler(
                        risk=self.risk,
                        get_balance=lambda: get_account_cash(self.client),
                        get_equity=lambda cash: account_equity(self.client, cash),
                        get_halt=self.buy_halt,
                    )
                    # Briefing runs as a background task within the group
                    tg.create_task(
                        self._run_briefing_with_lifecycle(),
                        name="daily_briefing",
                    )
                except Exception as e:
                    logger.warning(
                        f"[{Config.BOT_VERSION}] Could not start daily briefing scheduler: {e}",
                        exc_info=True,
                    )

                # v16.3: Telegram reporter — automated reports
                from src.telegram.notifier import notifier
                from src.telegram_reporter import TelegramReporter
                from src.db.price_history import price_db

                reporter = TelegramReporter(
                    notifier=notifier,
                    price_db=price_db,
                    intervals={
                        "hourly": Config.REPORT_INTERVAL_HOURLY,
                        "cron": Config.REPORT_INTERVAL_CRON,
                        "daily": Config.REPORT_INTERVAL_DAILY,
                        "weekly": Config.REPORT_INTERVAL_WEEKLY,
                    },
                    get_stats=lambda: self._reporter_stats(),
                )

                # Leak detection - sample RSS on every loop
                import psutil
                process = psutil.Process()
                boot_rss_mb = process.memory_info().rss / (1024 * 1024)
                cycle_count = 0
                seen_429 = self._reporter_stats().get("total_429", 0)
                import time as _time
                _cycle_start = _time.monotonic()

                # Watchdog heartbeat
                heartbeat_path = Path(
                    os.getenv("WATCHDOG_HEARTBEAT_FILE", str(get_data_dir() / "watchdog_heartbeat.txt"))
                )
                with contextlib.suppress(Exception):
                    heartbeat_path.parent.mkdir(parents=True, exist_ok=True)

                def _write_heartbeat() -> None:
                    with contextlib.suppress(Exception):
                        heartbeat_path.write_text(str(int(time.time())), encoding="utf-8")

                _write_heartbeat()  # initial

                # Main trading loop
                while self.running:
                    _cycle_start = _time.monotonic()
                    watch.begin()
                    problem: str | None = None
                    for game_id in self.target_games:
                        try:
                            await self.run_cycle(game_id)
                            problem = problem or self._cycle_problem
                        except Exception as e:
                            problem = f"ошибка в коде ({type(e).__name__}), подробности в логе"
                            logger.error(f"[CYCLE] run_cycle failed for {game_id}: {e}", exc_info=True)
                            await asyncio.sleep(5)  # Brief pause before retry

                    watch.end(problem)
                    cycle_count += 1
                    _write_heartbeat()
                    await self._publish_risk()

                    # v16.3: Record cycle stats for Telegram reporter
                    try:
                        cycle_time = _time.monotonic() - _cycle_start
                        total_429 = self._reporter_stats().get("total_429", 0)
                        reporter.record_cycle(
                            balance=getattr(self, '_last_balance', 0.0),
                            listings=getattr(self, '_last_listings', 0),
                            candidates=getattr(self, '_last_candidates', 0),
                            errors_429=total_429 - seen_429,
                            cycle_time=cycle_time,
                            drawdown=getattr(self, '_last_drawdown', 0.0),
                        )
                        seen_429 = total_429
                        # Check and send reports every 3 cycles
                        if cycle_count % 3 == 0:
                            await reporter.check_and_send_reports()
                    except Exception as e:
                        logger.debug(f"[Reporter] record/check error: {e}")

                    # Periodic GC + memory sample (every 10 cycles)
                    if cycle_count % 10 == 0:
                        gc.collect()
                        rss_mb = process.memory_info().rss / (1024 * 1024)
                        if rss_mb > 500 or rss_mb > 2 * boot_rss_mb:
                            logger.warning(
                                f"[{Config.BOT_VERSION} LEAK?] RSS={rss_mb:.1f}MB "
                                f"(boot={boot_rss_mb:.1f}MB). Will restart on next "
                                f"out-of-band error."
                            )
                            gc.collect()
                            gc.collect()

                    # Self-reflection (every SELF_REFLECTION_INTERVAL cycles)
                    try:
                        reflection = await self.self_reflection.maybe_run_reflection(cycle_count)
                        self.self_reflection.apply_spread_adjustment(reflection)
                    except Exception as e:
                        logger.debug(f"[{Config.BOT_VERSION}] self_reflection error: {e}")

                    # Quota-aware adaptive scan interval
                    delay = self._compute_scan_delay()
                    await asyncio.sleep(delay)

        except* asyncio.CancelledError:
            logger.info("Sniping loop cancelled (TaskGroup shutdown).")
        except* Exception as eg:
            # v14.9: TaskGroup aggregates exceptions from all tasks
            for exc in eg.exceptions:
                classification = classify(exc)
                if classification in ("FATAL", "UNKNOWN"):
                    report = ErrorReporter(exc, context={
                        "phase": "taskgroup",
                        "cycle_count": cycle_count if 'cycle_count' in locals() else 0,
                        "boot_rss_mb": f"{boot_rss_mb:.1f}" if 'boot_rss_mb' in locals() else "unknown",
                    })
                    logger.error(report.format_log())
                else:
                    logger.warning(
                        f"[{Config.BOT_VERSION}] Transient TaskGroup error "
                        f"({classification}): {type(exc).__name__}: {exc}",
                        exc_info=True,
                    )
            raise
        finally:
            # Clean shutdown of all resources
            await self._shutdown_resources()

    async def _run_briefing_with_lifecycle(self) -> None:
        """v14.9: Run daily briefing with proper lifecycle management."""
        if self.briefing_scheduler is None:
            return
        try:
            self.briefing_scheduler.start()
            # Keep the task alive until cancelled
            while self.running:
                await asyncio.sleep(60)
        except asyncio.CancelledError:
            logger.debug("Briefing task cancelled.")
        finally:
            with contextlib.suppress(Exception):
                await self.briefing_scheduler.stop()

    async def _shutdown_resources(self) -> None:
        """v14.9: Clean shutdown of all resources."""
        logger.info("Shutting down resources...")
        if self.client:
            with contextlib.suppress(Exception):
                await self.client.close()
        logger.info("Resources shutdown complete.")

    def _compute_scan_delay(self) -> float:
        """
        v14.9: Adaptive scan interval.

        Strategy:
        - Base: Config.SCAN_INTERVAL (default 30s)
        - If empty page: back off exponentially up to 5 min
        """
        from src.config import Config

        delay = float(Config.SCAN_INTERVAL)

        if self.empty_page_count > 0:
            delay = min(delay * self.empty_page_count, 300.0)

        delay = max(
            float(os.getenv("SCAN_INTERVAL_MIN_SECONDS", "30")),
            min(delay, float(os.getenv("SCAN_INTERVAL_MAX_SECONDS", "300"))),
        )
        return delay

    async def buy_halt(self) -> BuyHalt | None:
        """Why no item can be bought now, None when buys are allowed. Only for display."""
        halt = self.risk.buy_halt()
        if halt is None:
            try:
                halt = await self._buy_limit()
            except Exception as e:
                # /status and the health page must work without the limits too
                logger.warning(f"[HEALTH] buy limits unknown: {type(e).__name__}: {e}")
            if halt is not None:
                self.risk.note_halt(halt)
        return halt

    async def _buy_limit(self) -> BuyHalt | None:
        """Limits that refuse every buy outside of RiskManager.pre_trade_check.

        They are taken for the cheapest item the bot may buy (MIN_PRICE_USD), like in the gates:
        _simulate_dry_run_execution, LiquidityManager.can_spend, the inventory caps of
        execution_prepare.py.
        """
        from src.db.price_history import price_db

        drawdown_pct = self.risk.get_state().current_drawdown_pct
        dry_limit_pct = DynamicRiskManager().soft_halt_threshold * 100
        if Config.DRY_RUN and drawdown_pct >= dry_limit_pct:
            return BuyHalt(
                "dry_run_drawdown",
                f"просадка {drawdown_pct:.1f}% при пороге симуляции {dry_limit_pct:.1f}%",
            )

        held = await price_db.run_in_thread(price_db.get_total_equity, 0.0)
        cheapest = Config.MIN_PRICE_USD
        cash: float | None = getattr(self, "_last_balance", None)  # None before the first full cycle
        if cash is not None:
            known: HeldMoney | None = getattr(self, "_held", None)
            frozen = 0.0 if known and known.outside else held["frozen"]  # the balance lacks it already
            spendable = max(0.0, cash - Config.BALANCE_RESERVE_USD) - frozen
            if cheapest > min(spendable, cash * self.liquidity.rust_budget_pct):
                on_hold = f", из них удержано после продаж ${frozen:.2f}" if frozen > 0 else ""
                return BuyHalt("low_cash", f"мало денег для покупки: ${cash:.2f}{on_hold}", is_limit=True)
            spent = await price_db.run_in_thread(self.liquidity.get_today_spend)
            allowed = cash * self.liquidity.daily_limit_pct
            if spent + cheapest > allowed:
                return BuyHalt(
                    "daily_spend",
                    f"за день потрачено ${spent:.2f} при лимите ${allowed:.2f}",
                    "снимется в 00:00 UTC",
                    is_limit=True,
                )

        if (
            held["count"] >= Config.MAX_TOTAL_INVENTORY_ITEMS
            or held["assets"] + cheapest > Config.MAX_TOTAL_INVENTORY_VALUE
        ):
            return BuyHalt(
                "inventory_cap",
                f"инвентарь заполнен: {held['count']} из {Config.MAX_TOTAL_INVENTORY_ITEMS} предметов, "
                f"${held['assets']:.2f} из ${Config.MAX_TOTAL_INVENTORY_VALUE:.2f}",
                is_limit=True,
            )
        return None

    async def _publish_risk(self) -> None:
        """After every cycle: the health page and the messages about halted buys.

        Called from start() only, so a backtest (it calls run_cycle) does not get here.
        """
        from src.utils.health_server import health_state

        try:
            halt = await self.buy_halt()
            state = self.risk.get_state()
            health_state.mark_cycle(state.current_equity_usd, state.peak_equity_usd, state.current_drawdown_pct)
            health_state.set_daily_stats(state.daily_realized_pnl, state.daily_trade_count)
            health_state.set_halts(
                # The flag of RiskState is refreshed only when an item is checked
                soft_halt=state.current_drawdown_pct >= self.risk.soft_halt_drawdown_pct,
                daily_halt=state.daily_halt_active,
                reason=halt.full_text if halt else None,
            )
            pumps = self.pump_detector.stats()
            health_state.set_pump_stats(pumps["active_blacklist_size"], pumps["total_detections"])
            health_state.set_circuit_breakers(self.client.circuit_breaker_status())
            await self._tell_about_halt(None if halt is None or halt.is_limit else halt)
        except Exception as e:
            logger.warning(f"[HEALTH] risk state not published: {type(e).__name__}: {e}", exc_info=True)

    async def _tell_about_halt(self, halt: BuyHalt | None) -> None:
        """One message when a risk halt starts and one when it is over (None = no halt).

        The announced halt is kept in the DB, so a restart does not repeat the message. A message
        that still waits in the notifier's queue is lost with the process.
        A change of the reason during a halt is not announced, /status shows the current one.
        """
        from src.db.price_history import price_db
        from src.telegram.notifier import notifier

        if self._announced_halt is None:
            self._announced_halt = await price_db.run_in_thread(price_db.get_state, _HALT_KEY) or ""
        if (halt is not None) == bool(self._announced_halt):
            return
        if halt is not None:
            text = f"⛔ <b>Покупки остановлены</b>\nПричина: {halt.full_text}.\nПродажи продолжаются."
        else:
            text = f"✅ <b>Остановка покупок снята</b>\nПричина была: {self._announced_halt}."
        # One severity for both messages: they stay in order in the queue
        if not await notifier.accept(text, severity="warning"):
            return  # not delivered: try again after the next cycle
        self._announced_halt = halt.text if halt is not None else ""
        await price_db.run_in_thread(price_db.save_state, _HALT_KEY, self._announced_halt)

    async def _run_cycle_watch(self) -> None:
        """A task of its own: a cycle that hangs cannot report itself."""
        while self.running:
            await asyncio.sleep(_WATCH_EVERY_S)
            try:
                await self._tell_about_stale_cycle()
            except Exception as e:  # an error here would stop the whole TaskGroup
                logger.warning(f"[CYCLE] watch failed: {type(e).__name__}: {e}")

    async def _tell_about_stale_cycle(self) -> None:
        """One message when cycles stop working and one when they work again."""
        from src.telegram.notifier import notifier

        watch = self.cycle_watch
        if watch is None or watch.is_stale == self._announced_stale:
            return
        if watch.is_stale:
            minutes = int(watch.idle_s // 60)
            text = (
                f"🟠 <b>Торговый цикл не работает</b>\nУже {minutes} мин нет успешного прохода.\n"
                f"Причина: {html.escape(watch.problem)}.\nПокупки и продажи могут не идти, бот пробует снова сам."
            )
        else:
            text = "✅ <b>Торговый цикл снова работает</b>"
        if await notifier.accept(text, severity="warning"):
            self._announced_stale = not self._announced_stale

    def _reporter_stats(self) -> dict[str, Any]:
        """Collect stats for TelegramReporter from current bot state."""
        stats: dict[str, Any] = {}
        try:
            # Rate limiter
            if hasattr(self, 'client') and hasattr(self.client, 'rate_limiter_status'):
                rl = self.client.rate_limiter_status()
                mon = rl.get("_monitoring", {})
                stats["rate_limiter_margin"] = f"{mon.get('current_safety_margin', 0):.2f}"
                stats["total_429"] = mon.get("total_429", 0)
            # Risk state
            if hasattr(self, 'risk') and self.risk:
                rs = self.risk.get_state()
                stats["drawdown"] = rs.current_drawdown_pct
                stats["daily_trades"] = rs.daily_trade_count
        except Exception as e:
            logger.debug(f"[Reporter] stats collection error: {e}")
        return stats
    async def _run_maintenance_loop(self) -> None:
        """Periodic SQLite maintenance and state backup (every 8 hours)."""
        from src.db.price_history import price_db
        
        while self.running:
            await asyncio.sleep(8 * 3600)  # ~8 hours
            
            # 1. DB Maintenance
            try:
                await price_db.run_in_thread(price_db.wal_checkpoint)
                await price_db.run_in_thread(price_db.optimize)
                await _prune_in_batches(price_db, price_db.cleanup_old_prices, days=_retention_days("PRICE_RETENTION_DAYS", 30))
                await _prune_in_batches(price_db, price_db.cleanup_old_trades, days=_retention_days("TRADE_RETENTION_DAYS", 90))
                logger.info("[DB] Background WAL checkpoint + optimize + cleanup complete")
            except Exception as e:
                logger.warning(f"[DB] Background maintenance failed: {e}")

            # 2. Verified SQLite backup (backup API, rotated). Replaces the old git backup
            # of raw .db files (in /tmp, unchecked return codes, force-push).
            try:
                paths = await asyncio.get_running_loop().run_in_executor(None, price_db.backup)
                names = ", ".join(p.name for p in paths) or "none, today's copies exist"
                logger.info(f"[STATE-BACKUP] verified copies: {names}")
            except Exception as e:
                logger.error(f"[STATE-BACKUP] backup FAILED: {e}")

