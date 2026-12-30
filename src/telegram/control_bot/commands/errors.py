"""
errors.py — команда /errors: последние ошибки процесса прямо в панели.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command

from ..error_log import format_age, get_handler
from ..formatters import escape_md
from ..resilience import safe_call

logger = logging.getLogger("TelegramControl.commands.errors")
router = Router(name="telegram-control-errors")


@router.message(Command("errors"))
@safe_call
async def cmd_errors(message):
    handler = get_handler()
    records = handler.recent(10) if handler is not None else []
    if not records:
        await message.answer(
            "✅ *Ошибок с последнего запуска нет.*\n"
            "Здесь видны только ошибки, записанные в этом процессе. Подробности полного лога — на сервере."
        )
        return
    lines = [f"🧾 *Последние ошибки* ({len(records)}, новые сверху):", ""]
    for rec in records:
        lines.append(
            f"`{format_age(rec.at)}` {escape_md(rec.level)} "
            f"{escape_md(rec.logger)}\n    {escape_md(rec.text)}"
        )
    lines.append("")
    lines.append("Полный текст и трассировка — в логе на сервере.")
    await message.answer("\n".join(lines))
