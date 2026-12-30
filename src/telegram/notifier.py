"""
notifier.py — Lightweight Telegram notifier for the trading bot.

Why this exists:
The original `src.telegram.bot` and `src.telegram.control_bot` are
**command dispatchers** (a user types /balance → bot replies). They
are not designed to be called from the trading loop's hot path.

The trading bot needs to PUSH messages: "I made a buy", "I lost $X",
"circuit breaker tripped". This module is the bridge — it gives the
trading loop a one-line API to send alerts without depending on
aiogram dispatchers or importing the control_bot (which would create
a circular import since the control_bot imports from src.core.*).

Design:
- `Notifier` is a process-wide singleton (no module-level aiogram
  Bot/Dispatcher — we use aiohttp directly to avoid the dispatcher
  lifecycle coupling).
- All sends are throttled: at most 1 message per N seconds per
  severity (info / warning / error) to avoid Telegram rate limits
  during a crash storm. A held-back message is not lost: it waits in a
  queue and leaves together with the others when the window ends.
- On HTTP 429 the notifier waits `parameters.retry_after` seconds
  (https://core.telegram.org/bots/api#responseparameters) and resends.
- The notifier is fire-and-forget: if Telegram is down, the trading
  loop continues unaffected.

Usage (from any module, even from inside a coroutine):
    from src.telegram.notifier import notifier
    await notifier.buy(title="AK-47 | Redline (FT)", price=1.50)
    await notifier.error("Circuit breaker tripped for oracle")

Configuration is read from .env (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
TELEGRAM_ADMIN_IDS). If either is missing or a placeholder, the
notifier silently no-ops.
"""

from __future__ import annotations

import asyncio
import atexit
import html
import json
import logging
import os
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

import aiohttp

from src.telegram.notify_settings import quiet_now
from src.utils.data_dir import get_data_dir
from src.utils.telegram_html import clip_html, html_to_plain

logger = logging.getLogger("TelegramNotifier")


# Очередь, которую не меняли дольше этого срока (saved_at обновляется при каждом изменении),
# при восстановлении отбрасывается: такие уведомления уже не новость.
QUEUE_MAX_AGE_S: float = 6 * 3600


def default_queue_path() -> Path:
    """Файл очереди для процесса. Имя берётся из папки точки входа: торговый цикл, панель и
    control_bot запускаются из разных папок и не должны писать в один файл."""
    role = Path(sys.argv[0]).parent.name or "main"
    return get_data_dir() / f"notifier_queue_{role}.json"


def _retry_after_s(body: str) -> float:
    """`parameters.retry_after` of a Telegram 429 answer, in seconds (0 if absent)."""
    try:
        return max(0.0, float(json.loads(body)["parameters"]["retry_after"]))
    except (ValueError, KeyError, TypeError):
        return 0.0


class _TelegramNotifier:
    """
    Process-singleton Telegram notifier for the trading bot.

    See module docstring for design rationale.
    """

    # Throttle windows (seconds). A new message of severity X is held
    # back if one was sent in the last THROTTLE_S[X] seconds.
    THROTTLE_S: dict[str, float] = {
        "info": 60.0,        # buy/sell — at most 1/min
        "warning": 30.0,     # circuit breaker — at most 1/30s
        "error": 10.0,        # crashes — at most 1/10s
        "critical": 1.0,      # daily loss limit — almost never throttled
    }

    # After N consecutive failures nothing is sent for COOLDOWN_S seconds, new
    # messages wait in the queue; then one probe is sent, and its success closes the circuit.
    CB_FAIL_THRESHOLD: int = 5
    CB_COOLDOWN_S: float = 300.0  # 5 min

    # A network error or a 5xx answer does not say what Telegram wants: the alert waits this long, then is resent.
    TRANSIENT_RETRY_S: float = 30.0

    MAX_TEXT: int = 4000  # Telegram hard cap is 4096
    MAX_PENDING: int = 200  # per severity; beyond it the oldest message is dropped and logged

    def __init__(self, queue_path: Path | None = None) -> None:
        # queue_path=None: очередь только в памяти (тесты, скрипты). Процесс-владелец передаёт файл.
        self._queue_path = queue_path
        self._queue_save_failing = False  # чтобы ошибка записи не повторялась в логе на каждом изменении
        # Пачка, которую сейчас отправляем: остаётся в файле до ответа Telegram, чтобы не пропасть
        # при остановке процесса во время отправки (повтор после перезапуска, а не потеря)
        self._inflight: dict[str, tuple[str, str, bool]] = {}
        self._token: str = ""
        self._chat_id: str = ""
        self._admin_ids: set[str] = set()
        self._last_sent_at: dict[str, float] = {}
        self._session: aiohttp.ClientSession | None = None
        self._enabled: bool = False
        self._last_error_log: float = 0.0
        self._total_sent: int = 0
        self._total_throttled: int = 0
        self._total_failed: int = 0
        self._recent_messages: deque[tuple[float, str]] = deque(maxlen=50)

        # v12.7: circuit breaker state
        self._cb_consecutive_failures: int = 0
        self._cb_opened_at: float = 0.0  # 0.0 = closed
        self._cb_total_opens: int = 0
        self._cb_total_short_circuits: int = 0  # sends blocked by open CB

        # Messages waiting for their window: severity -> (text, parse_mode, silent)
        self._pending: dict[str, deque[tuple[str, str, bool]]] = {}
        self._flush_tasks: dict[str, asyncio.Task[None]] = {}
        self._retry_at: float = 0.0  # Telegram asked to stay silent until then (429)
        self._total_dropped: int = 0

    def configure(self) -> None:
        """Re-read .env values. Idempotent; call after env changes."""
        self._token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self._chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        admins_env = os.getenv("TELEGRAM_ADMIN_IDS", "").strip()
        if admins_env:
            self._admin_ids = {
                x.strip() for x in admins_env.split(",") if x.strip()
            }
        else:
            self._admin_ids = set()
        # "ROTATE_ME_*" is a placeholder left after .env rotation: stay silent.
        bogus = self._token.startswith("ROTATE_ME") or not self._token
        self._enabled = bool(self._token) and bool(self._chat_id) and not bogus
        if not self._enabled:
            logger.debug(
                "[notifier] disabled (token/chat_id missing or placeholder)"
            )

    def _clip(self, text: str, parse_mode: str) -> str:
        return clip_html(text, self.MAX_TEXT) if parse_mode == "HTML" else text[: self.MAX_TEXT]

    async def _ensure_session(self) -> aiohttp.ClientSession | None:
        if not self._enabled:
            return None
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10),
            )
        return self._session

    async def close(self) -> None:
        for task in self._flush_tasks.values():
            task.cancel()
        self._flush_tasks.clear()
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    def _wait_s(self, severity: str) -> float:
        """Seconds until a message of this severity may be sent (0 = now)."""
        window = self.THROTTLE_S.get(severity, 30.0)
        ready_at = max(self._last_sent_at.get(severity, 0.0) + window, self._retry_at)
        return max(0.0, ready_at - time.time())

    def _should_throttle(self, severity: str) -> bool:
        return self._wait_s(severity) > 0

    def _hold(
        self, severity: str, text: str, parse_mode: str, silent: bool, *, first: bool = False
    ) -> None:
        """Queue a message and make sure a task will send it when its window ends."""
        queue = self._pending.setdefault(severity, deque())
        if len(queue) >= self.MAX_PENDING:
            queue.popleft()
            self._total_dropped += 1
            logger.warning(f"[notifier] queue full ({severity}): oldest message dropped")
        message = (self._clip(text, parse_mode), parse_mode, silent)
        if first:
            queue.appendleft(message)
        else:
            queue.append(message)
        self._save_queue()
        task = self._flush_tasks.get(severity)
        if task is None or task.done():
            self._flush_tasks[severity] = asyncio.create_task(self._flush(severity))

    def _retry_later(self, severity: str, text: str, parse_mode: str, silent: bool) -> None:
        """Put an alert back at the front of the queue after a transient failure (no alert is lost)."""
        self._retry_at = max(self._retry_at, time.time() + self.TRANSIENT_RETRY_S)
        self._hold(severity, text, parse_mode, silent, first=True)

    def _save_queue(self) -> None:
        """Записывает очередь на диск, чтобы она пережила перезапуск. Ошибка записи не мешает отправке."""
        if self._queue_path is None:
            return
        data = {
            "saved_at": time.time(),
            "pending": {sev: [list(m) for m in q] for sev, q in self._pending.items() if q},
            "inflight": {sev: list(m) for sev, m in self._inflight.items()},
        }
        tmp = self._queue_path.with_suffix(".tmp")
        try:
            self._queue_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._queue_path)
            self._queue_save_failing = False
        except OSError as e:
            if not self._queue_save_failing:  # одна запись в логе на серию ошибок, не на каждое изменение
                logger.warning(f"[notifier] queue not saved ({type(e).__name__}); unsent alerts will not survive a restart")
            self._queue_save_failing = True

    def restore_queue(self) -> int:
        """Читает очередь, сохранённую до перезапуска. Возвращает число восстановленных сообщений.

        Старая очередь (старше QUEUE_MAX_AGE_S) и повреждённый файл отбрасываются с записью в лог.
        Отправка начинается в start_pending(), который вызывает процесс после старта.
        """
        if self._queue_path is None or not self._queue_path.exists():
            return 0
        try:
            data = json.loads(self._queue_path.read_text(encoding="utf-8"))
            saved_at = float(data["saved_at"])
            pending = data["pending"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning(f"[notifier] queue file unreadable, skipped: {type(e).__name__}")
            return 0
        if time.time() - saved_at > QUEUE_MAX_AGE_S:
            logger.warning("[notifier] saved queue is older than 6 h, dropped")
            return 0
        restored = 0
        # Пачка, отправка которой прервалась, идёт первой (она старше остальной очереди)
        for severity, item in (data.get("inflight") or {}).items():
            if isinstance(item, list) and len(item) == 3 and isinstance(item[0], str):
                self._pending.setdefault(severity, deque()).appendleft((item[0], str(item[1]), bool(item[2])))
                restored += 1
        for severity, items in pending.items():
            for item in items:
                if not (isinstance(item, list) and len(item) == 3 and isinstance(item[0], str)):
                    continue
                queue = self._pending.setdefault(severity, deque())
                queue.append((item[0], str(item[1]), bool(item[2])))
                restored += 1
        if restored:
            logger.info(f"[notifier] restored {restored} unsent message(s) from before the restart")
        return restored

    async def start_pending(self) -> None:
        """Запускает отправку восстановленных сообщений. Вызывается из точки входа после старта."""
        for severity, queue in self._pending.items():
            task = self._flush_tasks.get(severity)
            if queue and (task is None or task.done()):
                self._flush_tasks[severity] = asyncio.create_task(self._flush(severity))

    def _take_batch(self, severity: str) -> tuple[str, str, bool]:
        """Pop waiting messages that fit into one Telegram message, oldest first."""
        queue = self._pending[severity]
        text, parse_mode, silent = queue.popleft()
        while queue and queue[0][1:] == (parse_mode, silent):
            joined = f"{text}\n\n{queue[0][0]}"
            if len(joined) > self.MAX_TEXT:
                break
            text = joined
            queue.popleft()
        return text, parse_mode, silent

    async def _flush(self, severity: str) -> None:
        while self._pending.get(severity):
            wait = self._wait_s(severity)
            if self._cb_is_open():
                wait = max(wait, self._cb_opened_at + self.CB_COOLDOWN_S - time.time())
            if wait > 0:
                await asyncio.sleep(wait)
                continue
            text, parse_mode, silent = self._take_batch(severity)
            self._inflight[severity] = (text, parse_mode, silent)
            self._save_queue()
            try:
                await self._post(text, severity, parse_mode, silent)
            except asyncio.CancelledError:
                raise  # пачка остаётся в файле очереди и уйдёт после перезапуска
            except Exception as e:
                logger.warning(f"[notifier] send failed ({type(e).__name__}); the batch is kept for a retry")
                self._retry_later(severity, text, parse_mode, silent)
            self._inflight.pop(severity, None)
            self._save_queue()

    async def _send_raw(
        self,
        text: str,
        severity: str = "info",
        parse_mode: str = "HTML",
        silent: bool = False,
    ) -> bool:
        """Send a single message. True = sent now, False = queued for later, failed or disabled."""
        return await self._deliver(text, severity, parse_mode, silent) == "sent"

    async def _deliver(
        self, text: str, severity: str, parse_mode: str = "HTML", silent: bool = False
    ) -> str:
        """'sent', 'queued' (leaves when the window ends) or 'failed' (also when disabled)."""
        if not self._enabled:
            return "failed"

        # Тихие часы владельца: информационные сообщения приходят без звука, но не теряются.
        if severity == "info" and not silent and quiet_now():
            silent = True

        # v12.7: Circuit breaker check (before throttle so we don't
        # count CB-blocked sends as 'throttled' — those are different
        # concerns: throttle is rate-limiting, CB is fault-isolation).
        if self._cb_is_open():
            self._cb_total_short_circuits += 1
            self._hold(severity, text, parse_mode, silent)
            return "queued"

        if self._should_throttle(severity) or self._pending.get(severity):
            self._total_throttled += 1
            logger.debug(
                f"[notifier] held back severity={severity} "
                f"({self._total_throttled} total held back)"
            )
            self._hold(severity, text, parse_mode, silent)
            return "queued"

        if await self._post(text, severity, parse_mode, silent):
            return "sent"
        return "queued" if self._pending.get(severity) else "failed"  # a 429 puts it into the queue

    async def _post(self, text: str, severity: str, parse_mode: str, silent: bool) -> bool:
        """Call sendMessage once; a 429 puts the message back into the queue."""
        session = await self._ensure_session()
        if session is None:
            return False

        # v12.9: Security — never log the URL containing the bot token.
        # CVE-2026-27003 showed that logging bot URLs = token leak.
        # Use a redacted placeholder for any logging context instead.
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": self._chat_id,
            "text": self._clip(text, parse_mode),
            "disable_notification": silent,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode

        try:
            async with session.post(url, json=payload) as resp:
                if resp.status == 200:
                    self._last_sent_at[severity] = time.time()
                    self._total_sent += 1
                    self._recent_messages.append((time.time(), severity))
                    self._cb_record_success()
                    return True
                body = await resp.text()
                # 429 = rate limited by Telegram; back off
                if resp.status == 429:
                    # Not a fault of the service: the answer says when to retry, so the breaker stays closed.
                    self._total_failed += 1
                    self._last_sent_at[severity] = time.time()  # force throttle
                    self._retry_at = time.time() + _retry_after_s(body)
                    logger.warning(
                        f"[notifier] Telegram 429 (rate limit): {body[:200]}"
                    )
                    self._hold(severity, text, parse_mode, silent, first=True)
                elif resp.status == 400 and parse_mode and "can't parse entities" in body:
                    # Broken markup must not cost the alert: send the same text without it
                    logger.warning(f"[notifier] markup refused, sending plain text: {body[:200]}")
                    plain = html_to_plain(text) if parse_mode == "HTML" else text
                    return await self._post(plain, severity, "", silent)
                else:
                    self._total_failed += 1
                    self._cb_record_failure()
                    if resp.status >= 500:  # Telegram's fault, not the message's: resend later
                        self._retry_later(severity, text, parse_mode, silent)
                    # Don't spam the log on transient errors
                    now = time.time()
                    if now - self._last_error_log > 60:
                        self._last_error_log = now
                        logger.warning(
                            f"[notifier] HTTP {resp.status}: {body[:200]}"
                        )
                return False
        except Exception as e:
            self._total_failed += 1
            self._cb_record_failure()
            now = time.time()
            if now - self._last_error_log > 60:
                self._last_error_log = now
                # Redact bot token from error message (CVE-2026-27003)
                safe_err = str(e).replace(self._token, "<REDACTED>") if self._token else str(e)
                logger.warning(f"[notifier] send failed: {safe_err}")
            if isinstance(e, (aiohttp.ClientError, OSError, TimeoutError)):  # not a bug of ours
                self._retry_later(severity, text, parse_mode, silent)
            return False

    # ----------------------------------------------------------------
    # v12.7: Circuit breaker internals
    # ----------------------------------------------------------------
    def _cb_is_open(self) -> bool:
        """True if the circuit is currently OPEN (blocking sends)."""
        if self._cb_opened_at == 0.0:
            return False  # closed
        # If the cooldown has elapsed, transition to half-open: the
        # next send becomes a probe; success closes, failure re-opens.
        # We reset _cb_opened_at here so that _cb_record_failure can
        # re-open the circuit (otherwise the "if _cb_opened_at == 0.0"
        # guard would block the re-open).
        if time.time() - self._cb_opened_at >= self.CB_COOLDOWN_S:
            self._cb_opened_at = 0.0
            return False
        return True

    def _cb_record_success(self) -> None:
        """Call after a successful send. Closes the circuit if open."""
        if self._cb_opened_at > 0.0:
            logger.info(
                f"[notifier] Circuit breaker CLOSED after "
                f"{self._cb_consecutive_failures} consecutive failures"
            )
        self._cb_consecutive_failures = 0
        self._cb_opened_at = 0.0

    def _cb_record_failure(self) -> None:
        """Call after a send failure. Opens the circuit if threshold hit."""
        self._cb_consecutive_failures += 1
        if (
            self._cb_opened_at == 0.0
            and self._cb_consecutive_failures >= self.CB_FAIL_THRESHOLD
        ):
            self._cb_opened_at = time.time()
            self._cb_total_opens += 1
            logger.warning(
                f"[notifier] Circuit breaker OPENED after "
                f"{self._cb_consecutive_failures} consecutive failures. "
                f"Cooldown: {self.CB_COOLDOWN_S:.0f}s"
            )

    def cb_force_close(self) -> None:
        """Manual reset (admin override). Closes the circuit immediately."""
        if self._cb_opened_at > 0.0:
            logger.info("[notifier] Circuit breaker manually CLOSED")
        self._cb_opened_at = 0.0
        self._cb_consecutive_failures = 0

    def cb_force_open(self) -> None:
        """Manual trip (admin override). Opens the circuit for cooldown."""
        self._cb_opened_at = time.time()
        self._cb_total_opens += 1
        self._cb_consecutive_failures = self.CB_FAIL_THRESHOLD
        logger.warning("[notifier] Circuit breaker manually OPENED")

    # ---- High-level helpers used by the trading loop ----

    async def buy(
        self,
        title: str,
        price_usd: float,
        expected_sell_usd: float,
        strategy: str = "intra_spread",
    ) -> bool:
        """Alert: we just bought something."""
        margin = ((expected_sell_usd - price_usd) / price_usd * 100) if price_usd > 0 else 0
        safe_title = html.escape(str(title))
        text = (
            f"🟢 <b>КУПЛЕНО</b>\n"
            f"<code>{safe_title}</code>\n"
            f"Цена: ${price_usd:.2f} → цель продажи: ${expected_sell_usd:.2f} "
            f"(<b>{margin:+.1f}%</b>)\n"
            f"Стратегия: {strategy}"
        )
        return await self._send_raw(text, severity="info")

    async def listed(self, title: str, buy_price_usd: float, list_price_usd: float) -> bool:
        """Alert: an item we own was put up for sale."""
        return await self._send_raw(
            f"🏷️ <b>ВЫСТАВЛЕНО</b>\n<code>{html.escape(str(title))}</code>\n"
            f"Куплено: ${buy_price_usd:.2f} → цена: ${list_price_usd:.2f}",
            severity="info",
        )

    async def sell(
        self,
        title: str,
        buy_price_usd: float,
        sell_price_usd: float,
        profit_usd: float,
    ) -> bool:
        """Alert: an item was sold."""
        emoji = "🟢" if profit_usd >= 0 else "🔴"
        safe_title = html.escape(str(title))
        text = (
            f"{emoji} <b>ПРОДАНО</b>\n"
            f"<code>{safe_title}</code>\n"
            f"Куплено: ${buy_price_usd:.2f} → продано: ${sell_price_usd:.2f}\n"
            f"Прибыль: <b>${profit_usd:+.2f}</b>"
        )
        return await self._send_raw(text, severity="info")

    async def equity_milestone(
        self,
        cash: float,
        assets_value: float,
        total: float,
        items_count: int,
    ) -> bool:
        """Alert: equity crossed a $5 threshold (either up or down)."""
        text = (
            f"📊 <b>ИТОГ КАПИТАЛА</b>\n"
            f"Наличные: ${cash:.2f} | В предметах: ${assets_value:.2f}\n"
            f"Итого: <b>${total:.2f}</b> | Предметов: {items_count}"
        )
        return await self._send_raw(text, severity="info")

    async def error(self, message: str) -> bool:
        """Alert: non-fatal error (use sparingly)."""
        safe_message = html.escape(message[:3500])
        return await self._send_raw(
            f"⚠️ <b>ОШИБКА</b>\n{safe_message}",
            severity="warning",
        )

    async def crash(self, message: str) -> bool:
        """Alert: process is about to crash/restart (severity=critical)."""
        safe_message = html.escape(message[:3500])
        return await self._send_raw(
            f"🔴 <b>АВАРИЯ</b>\n{safe_message}",
            severity="critical",
        )

    async def circuit_open(self, name: str, cooldown_s: float) -> bool:
        """Alert: a circuit breaker tripped."""
        safe_name = html.escape(str(name))
        return await self._send_raw(
            f"⛔ <b>ЗАЩИТА СРАБОТАЛА</b>\n"
            f"<code>{safe_name}</code> — открыта\n"
            f"Пауза: {cooldown_s:.0f} с",
            severity="warning",
        )

    async def daily_briefing(
        self,
        total_equity: float,
        realized_pnl: float,
        items_holding: int,
        items_sold_today: int,
    ) -> bool:
        """Daily summary (severity=info, throttled to 1/24h by caller)."""
        emoji = "📈" if realized_pnl >= 0 else "📉"
        text = (
            f"🌅 <b>ДНЕВНАЯ СВОДКА</b>\n"
            f"{emoji} Прибыль за день: <b>${realized_pnl:+.2f}</b>\n"
            f"Капитал: ${total_equity:.2f}\n"
            f"В наличии: {items_holding} | Продано сегодня: {items_sold_today}"
        )
        return await self._send_raw(text, severity="info")

    async def custom(self, text: str, severity: str = "info") -> bool:
        """Send an arbitrary message with the given severity."""
        return await self._send_raw(text, severity=severity)

    async def accept(self, text: str, severity: str = "info") -> bool:
        """Like custom(), but True also when the message waits in the queue: do not send it again."""
        return await self._deliver(text, severity) != "failed"

    def stats(self) -> dict[str, Any]:
        """Diagnostic info for /status and logs."""
        return {
            "enabled": self._enabled,
            "total_sent": self._total_sent,
            "total_throttled": self._total_throttled,
            "total_failed": self._total_failed,
            "total_dropped": self._total_dropped,
            "pending": sum(len(q) for q in self._pending.values()),
            "throttle_windows": dict(self.THROTTLE_S),
            "last_sent_per_severity": dict(self._last_sent_at),
            "recent_count": len(self._recent_messages),
            "circuit_breaker": {
                "state": "open" if self._cb_is_open() else "closed",
                "consecutive_failures": self._cb_consecutive_failures,
                "fail_threshold": self.CB_FAIL_THRESHOLD,
                "cooldown_s": self.CB_COOLDOWN_S,
                "total_opens": self._cb_total_opens,
                "total_short_circuits": self._cb_total_short_circuits,
                "opened_at": self._cb_opened_at,
            },
        }


notifier = _TelegramNotifier(queue_path=default_queue_path())
notifier.configure()
notifier.restore_queue()


def _cleanup_notifier() -> None:
    """Ensure the aiohttp session is closed on process exit."""
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(notifier.close())
        else:
            loop.run_until_complete(notifier.close())
    except Exception:
        pass


atexit.register(_cleanup_notifier)


def reconfigure() -> None:
    """Re-read .env (call after loading a new .env at runtime)."""
    notifier.configure()
