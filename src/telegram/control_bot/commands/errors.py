"""
errors.py — команда /errors: последние ошибки процесса прямо в панели.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command

from ..error_log import ErrorRecord, format_age, get_handler
from ..formatters import escape_md
from ..outgoing import MAX_TEXT, visible_length
from ..resilience import safe_call

logger = logging.getLogger("TelegramControl.commands.errors")
router = Router(name="telegram-control-errors")


def _errors_text(records: list[ErrorRecord]) -> str:
    """Новые сверху; если все не помещаются в сообщение, самые старые убираются целиком."""
    entries = [
        f"`{format_age(rec.at)}` {escape_md(rec.level)} "
        f"{escape_md(rec.logger)}\n    {escape_md(rec.text)}"
        for rec in records
    ]
    for shown in range(len(entries), 0, -1):
        count = str(shown) if shown == len(entries) else f"показано {shown} из {len(entries)}"
        text = "\n".join([
            f"🧾 *Последние ошибки* ({count}, новые сверху):",
            "",
            *entries[:shown],
            "",
            "Полный текст и трассировка — в логе на сервере.",
        ])
        if visible_length(text) <= MAX_TEXT:
            break
    return text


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
    await message.answer(_errors_text(records))
