"""
utils.py — Utility commands: /clock (view sync status) + /refresh (re-sync).

Small commands for clock sync and cache refresh — separate from the
main lifecycle/control/views groups.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command

from src.utils.clock_sync import clock_sync

from ..keyboards import BTN_CLOCK, BTN_REFRESH
from ..resilience import safe_call

logger = logging.getLogger("TelegramControl.commands.utils")
router = Router(name="telegram-control-utils")


# ============================================================
# Misc: clock, refresh
# ============================================================
@router.message(Command("clock"))
@router.message(F.text == BTN_CLOCK)
@safe_call
async def cmd_clock(message):
    cs = clock_sync.get_status()
    ago = cs["last_sync_ago_seconds"]
    text = (
        f"🕐 *Синхронизация часов*\n\n"
        f"   Сдвиг: `{cs['offset_seconds']} с`\n"
        f"   Последняя синхронизация: `{'никогда' if ago is None else f'{ago} с назад'}`\n"
        f"   Синхронизаций: `{cs['sync_count']}`\n"
        f"   Предупреждений о сдвиге: `{cs['drift_warnings']}`\n"
        f"   Нужно обновить: `{cs['needs_refresh']}`\n"
        f"   *В норме:* `{cs['is_healthy']}`\n\n"
        f"   ⚠️ DMarket отклоняет запросы, если сдвиг больше 120 с"
    )
    await message.answer(text)


@router.message(Command("refresh"))
@router.message(F.text == BTN_REFRESH)
@safe_call
async def cmd_refresh(message):
    await message.answer("🔄 Обновляю синхронизацию и кеши...")
    try:
        await clock_sync.sync_with_dmarket()
        cs = clock_sync.get_status()
        await message.answer(
            f"✅ *Обновлено!*\n\n"
            f"   Новый сдвиг: `{cs['offset_seconds']} с`\n"
            f"   В норме: `{cs['is_healthy']}`\n"
            f"   Последняя синхронизация: `{cs['last_sync_ago_seconds']} с назад`"
        )
    except Exception as e:
        logger.warning(f"Refresh failed: {e}", exc_info=False)
        await message.answer("❌ Обновить не удалось. Подробности в логе.")
