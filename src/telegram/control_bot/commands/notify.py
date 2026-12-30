"""
notify.py — команда /notify: выключатели плановых отчётов и тихие часы.

  /notify                        показать текущие настройки
  /notify report hourly off      выключить отчёт (hourly, cron, daily, weekly); on — включить
  /notify quiet 23 7 +3          тихие часы с 23:00 до 07:00 по времени +3 от UTC
  /notify quiet off              выключить тихие часы
  /notify utc +3                 только часовой пояс

Тихие часы не отключают сообщения: информационные уходят без звука. Ошибки и аварии звука не теряют.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command

from src.telegram import notify_settings as ns

from ..resilience import safe_call

logger = logging.getLogger("TelegramControl.commands.notify")
router = Router(name="telegram-control-notify")

REPORT_NAMES = {
    "hourly": "каждый час",
    "cron": "каждые 5 ч",
    "daily": "раз в сутки",
    "weekly": "раз в неделю",
}
USAGE = (
    "Примеры:\n"
    "`/notify report hourly off`\n"
    "`/notify quiet 23 7 +3`\n"
    "`/notify quiet off`\n"
    "`/notify utc +3`"
)


def _parse_offset(text: str) -> int | None:
    try:
        value = int(text.replace("+", ""))
    except ValueError:
        return None
    return value if -12 <= value <= 14 else None


def _render(s: ns.NotifySettings) -> str:
    reports = "\n".join(
        f"   {'✅' if s.report_enabled(k) else '🔕'} {k} ({REPORT_NAMES[k]})" for k in ns.REPORT_TYPES
    )
    if s.quiet_from is None or s.quiet_to is None:
        quiet = "выключены"
    else:
        quiet = f"с {s.quiet_from:02d}:00 до {s.quiet_to:02d}:00 (UTC{s.utc_offset:+d})"
        if s.is_quiet():
            quiet += ", сейчас тихо"
    return f"🔔 *Уведомления*\n\n*Плановые отчёты:*\n{reports}\n\n*Тихие часы:* {quiet}\n\n{USAGE}"


@router.message(Command("notify"))
@safe_call
async def cmd_notify(message):
    args = (message.text or "").split()[1:]
    settings = ns.load()
    if not args:
        await message.answer(_render(settings))
        return

    head = args[0].lower()
    if head == "report" and len(args) == 3 and args[1] in ns.REPORT_TYPES and args[2] in ("on", "off"):
        settings.reports[args[1]] = args[2] == "on"
    elif head == "quiet" and len(args) == 2 and args[1].lower() == "off":
        settings.quiet_from = settings.quiet_to = None
    elif head == "quiet" and len(args) in (3, 4):
        try:
            start, end = int(args[1]), int(args[2])
        except ValueError:
            start = end = -1
        offset = _parse_offset(args[3]) if len(args) == 4 else settings.utc_offset
        if not (0 <= start <= 23 and 0 <= end <= 23) or offset is None:
            await message.answer("⚠️ Часы — от 0 до 23, пояс — от -12 до +14.\n" + USAGE)
            return
        settings.quiet_from, settings.quiet_to = start, end
        settings.utc_offset = offset
    elif head == "utc" and len(args) == 2 and _parse_offset(args[1]) is not None:
        settings.utc_offset = _parse_offset(args[1])
    else:
        await message.answer("⚠️ Команда не распознана.\n" + USAGE)
        return

    try:
        ns.save(settings)
    except OSError as e:
        logger.warning("notify settings not saved: %s", type(e).__name__)
        await message.answer("❌ Настройки не сохранились. Подробности в логе.")
        return
    await message.answer(_render(settings))
