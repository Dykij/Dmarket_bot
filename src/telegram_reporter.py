"""
telegram_reporter.py — Automated Telegram reports with 4 cadences.

Sends structured reports to Telegram based on elapsed time since last send.
Uses existing scanning_state table (via price_db) for timestamp persistence.
Uses existing notifier singleton for message delivery.

Report types:
  'hourly'  — every 1h  — brief cycle stats
  'cron'    — every 5h  — launch confirmation, 429 count, oracle status
  'daily'   — every 24h — full daily summary
  'weekly'  — every 7d  — trends, forecasts

Integration: called from scheduler.py after each main-loop cycle.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from src.telegram import notify_settings

logger = logging.getLogger("TelegramReporter")

# Report type -> default interval (seconds)
DEFAULT_INTERVALS: dict[str, int] = {
    "hourly": 3600,
    "cron": 18000,
    "daily": 86400,
    "weekly": 604800,
}

# State key prefix in scanning_state table
_STATE_PREFIX = "report_last_sent_"


class TelegramReporter:
    """Automated Telegram reporter with 4 cadences.

    Args:
        notifier: TelegramNotifier singleton (src.telegram.notifier)
        price_db: PriceHistoryDB singleton (src.db.price_history)
        intervals: override default intervals (seconds per report type)
        get_stats: async callable returning current stats dict
    """

    def __init__(
        self,
        notifier: Any,
        price_db: Any,
        intervals: dict[str, int] | None = None,
        get_stats: Any = None,
    ) -> None:
        self._notifier = notifier
        self._db = price_db
        self._intervals = {**DEFAULT_INTERVALS, **(intervals or {})}
        self._get_stats = get_stats
        self._boot_time = time.time()
        # In-session counters (reset each run)
        self._session_cycles = 0
        self._session_listings = 0
        self._session_candidates = 0
        self._session_429 = 0
        self._session_cycle_times: list[float] = []
        self._last_balance = 0.0
        self._last_drawdown = 0.0
        self._state_after_send: dict[str, float] = {}  # saved only when the report has left

    def record_cycle(
        self,
        balance: float = 0.0,
        listings: int = 0,
        candidates: int = 0,
        errors_429: int = 0,
        cycle_time: float = 0.0,
        drawdown: float = 0.0,
    ) -> None:
        """Record one cycle's stats (called from main loop)."""
        self._session_cycles += 1
        self._session_listings += listings
        self._session_candidates += candidates
        self._session_429 += errors_429
        if cycle_time > 0:
            self._session_cycle_times.append(cycle_time)
        if balance > 0:
            self._last_balance = balance
        self._last_drawdown = drawdown

    async def check_and_send_reports(self) -> None:
        """Check all report types and send those whose interval has elapsed."""
        now = time.time()
        for report_type, interval in self._intervals.items():
            try:
                last_sent = self._get_last_sent(report_type)
                if not notify_settings.load().report_enabled(report_type):
                    # Выключено владельцем: отчёт не шлём, но и не копим долг на включение
                    if (now - last_sent) >= interval:
                        self._update_last_sent(report_type, now)
                    continue
                if (now - last_sent) >= interval:
                    self._state_after_send = {}
                    text = await self._generate_report(report_type)
                    if text:
                        ok = await self._notifier.accept(text, severity="info")
                        if ok:
                            self._update_last_sent(report_type, now)
                            self._save_state(self._state_after_send)
                            logger.info(
                                f"[Reporter] {report_type} report sent "
                                f"(interval={interval}s)"
                            )
                        else:
                            logger.warning(
                                f"[Reporter] {report_type} report send failed"
                            )
            except Exception as e:
                logger.debug(f"[Reporter] {report_type} report error: {e}")

    def _get_last_sent(self, report_type: str) -> float:
        """Get last sent timestamp from scanning_state table."""
        key = f"{_STATE_PREFIX}{report_type}"
        try:
            val = self._db.get_state(key)
            return float(val) if val else 0.0
        except Exception:
            return 0.0

    def _update_last_sent(self, report_type: str, ts: float) -> None:
        """Update last sent timestamp in scanning_state table."""
        key = f"{_STATE_PREFIX}{report_type}"
        try:
            self._db.save_state(key, str(ts))
        except Exception as e:
            logger.debug(f"[Reporter] Failed to update {report_type} ts: {e}")

    def _save_state(self, values: dict[str, float]) -> None:
        for key, value in values.items():
            try:
                self._db.save_state(key, str(value))
            except Exception as e:
                logger.debug(f"[Reporter] Failed to save {key}: {e}")

    async def _generate_report(self, report_type: str) -> str:
        """Generate report text based on type."""
        generators = {
            "hourly": self._report_hourly,
            "cron": self._report_cron,
            "daily": self._report_daily,
            "weekly": self._report_weekly,
        }
        gen = generators.get(report_type)
        if not gen:
            return ""
        try:
            return await gen()
        except Exception as e:
            logger.warning(f"[Reporter] {report_type} generation error: {e}")
            return ""

    # ------------------------------------------------------------------
    # Report generators
    # ------------------------------------------------------------------

    async def _report_hourly(self) -> str:
        """Hourly: brief status."""
        avg_time = (
            sum(self._session_cycle_times[-60:]) /
            max(len(self._session_cycle_times[-60:]), 1)
        )
        uptime_min = (time.time() - self._boot_time) / 60
        lines = [
            "<b>ЧАСОВОЙ СТАТУС</b>",
            f"Работа: {uptime_min:.0f} мин | Циклов: {self._session_cycles}",
            f"Листингов: {self._session_listings} | Кандидатов: {self._session_candidates}",
            f"Баланс: ${self._last_balance:.2f} | Просадка: {self._last_drawdown:.1f}%",
            f"Ошибок 429: {self._session_429} | Средний цикл: {avg_time:.1f} с",
        ]
        return "\n".join(lines)

    async def _report_cron(self) -> str:
        """Cron (every 5h): launch confirmation + detailed stats."""
        avg_time = (
            sum(self._session_cycle_times) /
            max(len(self._session_cycle_times), 1)
        )
        uptime_min = (time.time() - self._boot_time) / 60
        lines = [
            "<b>ОТЧЁТ КАЖДЫЕ 5 Ч</b>",
            f"Время работы: {uptime_min:.0f} мин",
            f"Циклов: {self._session_cycles}",
            f"Получено листингов: {self._session_listings}",
            f"Найдено кандидатов: {self._session_candidates}",
            f"Ошибок 429: {self._session_429}",
            f"Среднее время цикла: {avg_time:.1f} с",
            f"Баланс: ${self._last_balance:.2f}",
            f"Просадка: {self._last_drawdown:.1f}%",
        ]
        # Oracle status (if available)
        stats = await self._safe_get_stats()
        if stats:

            if "rate_limiter_margin" in stats:
                lines.append(f"Запас по лимиту: {stats['rate_limiter_margin']}")
        return "\n".join(lines)

    async def _report_daily(self) -> str:
        """Daily: full summary."""
        avg_time = (
            sum(self._session_cycle_times) /
            max(len(self._session_cycle_times), 1)
        )
        # The first report leaves before the first balance is known: 0 is "unknown", not a minimum.
        # Zeros saved by older versions are left out too.
        saved = (float(self._db.get_state(f"report_{end}_balance") or "0") for end in ("min", "max"))
        known = [b for b in (self._last_balance, *saved) if b > 0]
        balance_range = "n/a"
        if known:
            min_balance, max_balance = min(known), max(known)
            balance_range = f"${min_balance:.2f} - ${max_balance:.2f}"
            self._state_after_send = {"report_max_balance": max_balance, "report_min_balance": min_balance}

        lines = [
            "<b>СУТОЧНЫЙ ОТЧЁТ</b>",
            f"Циклов: {self._session_cycles}",
            f"Листингов: {self._session_listings}",
            f"Кандидатов: {self._session_candidates}",
            f"Ошибок 429: {self._session_429}",
            f"Средний цикл: {avg_time:.1f} с",
            f"Баланс: ${self._last_balance:.2f}",
            f"Диапазон баланса (за всё время): {balance_range}",
            f"Просадка: {self._last_drawdown:.1f}%",
        ]
        stats = await self._safe_get_stats()
        if stats:

            if "rate_limiter_margin" in stats:
                lines.append(f"Запас по лимиту: {stats['rate_limiter_margin']}")
        return "\n".join(lines)

    async def _report_weekly(self) -> str:
        """Weekly: trends and forecasts."""
        # Read stored daily snapshots
        prev_cycles = float(self._db.get_state("report_weekly_cycles") or "0")
        prev_429 = float(self._db.get_state("report_weekly_429") or "0")
        prev_balance = float(self._db.get_state("report_weekly_balance") or "0")

        # The counters start from zero with every run: after a restart there is nothing to subtract
        if self._get_last_sent("weekly") < self._boot_time:
            prev_cycles = prev_429 = 0.0
        cycles_delta = self._session_cycles - prev_cycles
        errors_delta = self._session_429 - prev_429
        change = f" ({self._last_balance - prev_balance:+.2f})" if prev_balance > 0 else ""

        # Store for next week
        self._state_after_send = {
            "report_weekly_cycles": self._session_cycles,
            "report_weekly_429": self._session_429,
            "report_weekly_balance": self._last_balance,
        }

        lines = [
            "<b>НЕДЕЛЬНЫЙ ОТЧЁТ</b>",
            f"Циклов всего: {self._session_cycles} ({cycles_delta:+.0f} за неделю)",
            f"Ошибок 429 всего: {self._session_429} ({errors_delta:+.0f} за неделю)",
            f"Баланс: ${self._last_balance:.2f}{change}",
            f"Просадка: {self._last_drawdown:.1f}%",
            f"Среднее время цикла: "
            f"{sum(self._session_cycle_times) / max(len(self._session_cycle_times), 1):.1f}s",
        ]
        return "\n".join(lines)

    async def _safe_get_stats(self) -> dict[str, Any] | None:
        """Safely call get_stats callback."""
        if not self._get_stats:
            return None
        try:
            result = self._get_stats()
            if hasattr(result, "__await__"):
                return await result
            return result
        except Exception as e:
            logger.debug(f"[Reporter] get_stats error: {e}")
            return None
