"""
daily_briefing.py — Daily P&L + risk report scheduler (v12.5).

Runs as a background asyncio task inside the main bot loop. Every UTC
midnight it:
  1. Pulls the current equity and the totals of the day that has just ended
  2. Pulls the risk manager's state (daily loss, drawdown, halts)
  3. Pulls the most recent equity_snapshots for trend
  4. Pulls risk_events log for any kill-switch trips
  5. Sends a single Telegram message (throttled to 1/day by the notifier)
  6. Records today's final equity snapshot to SQLite for crash-recovery

Public API:
    scheduler = DailyBriefingScheduler(
        risk=risk_manager,
        notifier=notifier,
        price_db=price_db,
        get_balance=async_callable_returning_usd,
    )
    task = asyncio.create_task(scheduler.run())
    # ... in shutdown:
    await scheduler.stop()
"""

from __future__ import annotations

from src.config import Config  # P1-20: centralized DRY_RUN
import asyncio
import contextlib
import html
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from src.db.price_history import price_db
from src.risk.risk_manager import BuyHalt, DaySummary
# P1-1: Lazy import

logger = logging.getLogger("DailyBriefing")


def _get_notifier():
    """P1-1: Lazy import notifier to avoid core->telegram coupling at import time."""
    from src.telegram.notifier import notifier
    return notifier


class DailyBriefingScheduler:
    """
    Schedules a daily Telegram briefing at UTC midnight.

    Robustness features:
    - Skips a day if the bot is restarted mid-day (sends at the next midnight)
    - Catches all exceptions; never crashes the bot
    - Reschedules within 1 second if the bot is started mid-day
    - Records equity snapshot to SQLite before sending (crash-recovery)
    """

    def __init__(
        self,
        risk,  # RiskManager instance
        get_balance: Callable[[], Awaitable[float]],
        get_equity: Callable[[float], Awaitable[dict]] | None = None,
        hour: int = 0,
        minute: int = 0,
        get_halt: Callable[[], Awaitable[BuyHalt | None]] | None = None,
    ) -> None:
        """
        Args:
            risk: RiskManager instance (for risk state in the briefing)
            get_balance: async callable returning current USD balance
            get_equity: optional async callable(usd_balance) -> {cash, assets, total, count}
                        (defaults to price_db.get_total_equity)
            hour: UTC hour to send (default 0 = midnight)
            minute: UTC minute (default 0)
            get_halt: optional async callable returning why buys are stopped now
                      (defaults to risk.buy_halt, which does not know the spending limits)
        """
        self._get_halt = get_halt
        self._risk = risk
        self._get_balance = get_balance
        self._get_equity: Callable[[float], Awaitable[dict]] = get_equity or self._default_equity
        self._hour = hour
        self._minute = minute
        self._task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None
        self._last_sent_date: str | None = None
        self._startup_sent: bool = False
        self._consecutive_failures: int = 0

    def start(self) -> asyncio.Task:
        """Launch the scheduler as a background task. Returns the task."""
        if self._task is not None and not self._task.done():
            logger.warning("[Briefing] Scheduler already running")
            return self._task
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._run(), name="daily-briefing")
        logger.info(f"[Briefing] Scheduler started (UTC {self._hour:02d}:{self._minute:02d})")
        return self._task

    async def stop(self) -> None:
        """Stop the scheduler cleanly."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        logger.info("[Briefing] Scheduler stopped")

    async def send_now(self, note: str = "") -> bool:
        """Force-send a briefing right now (e.g. on bot startup, /briefing command)."""
        self._last_sent_date = self._current_date()
        return await self._send_briefing(note=note or "manual")

    async def _run(self) -> None:
        """Main loop: wait until next UTC HH:MM, send briefing, repeat."""
        assert self._stop_event is not None
        try:
            # Send a startup briefing immediately if the bot started
            # mid-day (so the user knows the bot is alive even before
            # midnight arrives). Throttled to once per process lifetime.
            if not self._startup_sent:
                try:
                    # Small delay to let the bot fully boot first
                    await asyncio.wait_for(
                        self._stop_event.wait(), timeout=30.0
                    )
                except asyncio.TimeoutError:
                    pass
                if not self._stop_event.is_set():
                    await self._send_briefing(note="startup")
                    self._startup_sent = True
                    self._last_sent_date = self._current_date()

            while not self._stop_event.is_set():
                now = datetime.now(timezone.utc)
                # Compute next briefing time
                target = now.replace(
                    hour=self._hour, minute=self._minute, second=0, microsecond=0
                )
                if target <= now:
                    # Already past today's HH:MM; schedule tomorrow
                    target += timedelta(days=1)  # day + 1 raised on the last day of a month
                sleep_s = (target - now).total_seconds()
                logger.debug(
                    f"[Briefing] Next briefing in {sleep_s:.0f}s "
                    f"(at {target.isoformat()})"
                )
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(), timeout=sleep_s
                    )
                    return  # stop event set
                except asyncio.TimeoutError:
                    pass
                if self._stop_event.is_set():
                    return
                # Sleep done — but make sure we don't double-send
                today = self._current_date()
                if self._last_sent_date == today:
                    continue
                await self._send_briefing(note="scheduled")
                self._last_sent_date = today
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.exception(f"[Briefing] Fatal error in scheduler loop: {e}")

    async def _send_briefing(self, note: str = "") -> bool:
        """Compose and send the daily briefing. Returns True on success."""
        self._consecutive_failures += 1
        try:
            # 1. Pull current state
            balance = await self._safe_get_balance()
            equity = await self._safe_get_equity(balance)
            risk_state = self._risk.get_state()
            halt = await self._get_halt() if self._get_halt else self._risk.buy_halt()
            # At 00:00 UTC the counters are already reset: report the day that has just ended
            day = self._finished_day() if note == "scheduled" else None
            day_start = self._today_start_ts()
            if day is not None:
                day_start -= 86400
                pnl, trades, blocked = day.realized_pnl, day.trade_count, day.blocked_count
            else:
                pnl = risk_state.daily_realized_pnl
                trades, blocked = risk_state.daily_trade_count, risk_state.blocked_count_today
            holdings = equity.get("count", 0) if isinstance(equity, dict) else 0
            sold_today_cur = await price_db.run_in_thread(
                price_db.state_conn.execute,
                "SELECT COUNT(*) as c FROM virtual_inventory "
                "WHERE status='sold' AND sold_at >= ? AND sold_at < ?",
                (day_start, day_start + 86400),
            )
            sold_today = (await price_db.run_in_thread(sold_today_cur.fetchone))["c"]

            # 2. Compute delta vs yesterday (if snapshot exists)
            snapshots = await price_db.run_in_thread(price_db.get_equity_snapshots, days=2)
            # By date: at 00:00 UTC the row of the new day does not exist yet
            earlier = [s for s in snapshots if s["date"] < self._current_date()]
            yesterday_total = earlier[-1]["total"] if earlier else None
            delta_str = ""
            if yesterday_total is not None and yesterday_total > 0:
                delta_pct = ((equity["total"] - yesterday_total) / yesterday_total) * 100
                sign = "+" if delta_pct >= 0 else ""
                delta_str = f" ({sign}{delta_pct:.2f}% vs yesterday)"

            # 3. Compose message
            emoji = "📈" if pnl >= 0 else "📉"
            msg_lines = [
                f"{emoji} <b>DAILY BRIEFING</b> — {day.date if day else self._current_date()} UTC",
                f"Mode: {'🧪 DRY_RUN' if self._is_dry() else '💸 LIVE'}",
                f"Note: {note}",
                "",
                f"💰 Cash: ${equity['cash']:.2f}",
                f"📦 Assets: ${equity['assets']:.2f} ({holdings} items)",
                f"💎 Total Equity: <b>${equity['total']:.2f}</b>{delta_str}",
                "",
                f"📊 PnL of the day: <b>${pnl:+.2f}</b>",
                f"🔄 Trades: {trades}/{risk_state.daily_trade_limit} (blocked: {blocked})",
                f"📉 Drawdown: {risk_state.current_drawdown_pct:.1f}% "
                f"(max: {risk_state.max_drawdown_pct:.1f}%)",
                f"🏷️ Sold: {sold_today}",
            ]
            if day is not None and day.halts:
                msg_lines.append(f"⚠️ <b>За день покупки останавливались:</b> {html.escape('; '.join(day.halts))}")
            if halt is not None:
                msg_lines.append(f"⛔ <b>Сейчас покупки остановлены:</b> {html.escape(halt.full_text)}")

            # v12.6: Pump-blacklist summary (active items still blocked)
            if self._risk.pump_detector is not None:
                pd_stats = self._risk.pump_detector.stats()
                active = pd_stats.get("active_blacklist_size", 0)
                if active > 0:
                    msg_lines.append(
                        f"🚨 <b>Pump-blacklist:</b> {active} item(s) blocked "
                        f"(total detections: {pd_stats.get('total_detections', 0)})"
                    )

            # 4. Risk events of the same day
            events = await price_db.run_in_thread(price_db.get_risk_events_today, days_ago=1 if day else 0)
            if events:
                msg_lines.append("")
                msg_lines.append(f"⚠️ <b>Risk events: {len(events)}</b>")
                for e in events[:5]:
                    msg_lines.append(
                        f"  [{e['severity']}] {e['type']}: {html.escape(str(e['details'])[:80])}"
                    )

            text = "\n".join(msg_lines)

            # 5. Record equity snapshot FIRST (so a Telegram failure
            # doesn't lose the data).
            try:
                await price_db.run_in_thread(
                    price_db.record_equity_snapshot,
                    cash=equity["cash"],
                    assets=equity["assets"],
                    total=equity["total"],
                    realized_pnl=risk_state.daily_realized_pnl,  # the row belongs to the current date
                    note=note,
                )
            except Exception as e:
                logger.warning(f"[Briefing] Failed to record equity snapshot: {e}", exc_info=True)

            # 6. Send via Telegram (severity=info, throttled to 1/min by
            # the notifier — but daily briefings are only 1/day so OK).
            ok = await _get_notifier().accept(text, severity="info")
            self._consecutive_failures = 0
            if ok:
                logger.info(f"[Briefing] Sent or queued ({note})")
            else:
                logger.info("[Briefing] Not sent: the notifier is disabled or Telegram does not answer")
            return ok
        except Exception as e:
            logger.exception(f"[Briefing] Failed to send ({note}): {e}")
            return False

    def _finished_day(self) -> DaySummary | None:
        """Yesterday's totals. None when the bot has not seen that day end."""
        day = self._risk.previous_day
        yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
        return day if day is not None and day.date == yesterday else None

    @staticmethod
    def _current_date() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    @staticmethod
    def _today_start_ts() -> float:
        now = datetime.now(timezone.utc)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight.timestamp()

    @staticmethod
    def _is_dry() -> bool:

        from dotenv import load_dotenv
        load_dotenv(override=False)
        return Config.DRY_RUN

    async def _safe_get_balance(self) -> float:
        try:
            return float(await self._get_balance())
        except Exception as e:
            logger.debug(f"[Briefing] get_balance failed: {e}")
            return 0.0

    async def _safe_get_equity(self, balance: float) -> dict:
        try:
            return await self._get_equity(balance)
        except Exception as e:
            logger.debug(f"[Briefing] get_equity failed: {e}")
            return {"cash": balance, "assets": 0.0, "total": balance, "count": 0}

    async def _default_equity(self, balance: float) -> dict:
        """Default equity calculator using price_db (DB-only, no network)."""
        return await asyncio.to_thread(price_db.get_total_equity, balance)
