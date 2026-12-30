"""
lifecycle.py — Welcome + help + settings.

Informational commands that don't touch state or external APIs.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command

from src.config import Config
from src.utils.fee_utils import get_sell_fee_rate

from ..formatters import escape_md
from ..keyboards import get_main_keyboard
from ..resilience import safe_call

logger = logging.getLogger("TelegramControl.commands.lifecycle")
router = Router(name="telegram-control-lifecycle")


# ============================================================
# Welcome
# ============================================================
@router.message(Command("start"))
@safe_call
async def cmd_start(message):
    mode = "🧪 СИМУЛЯЦИЯ (DRY_RUN)" if Config.DRY_RUN else "💸 БОЕВАЯ ТОРГОВЛЯ"
    text = (
        f"🤖 *DMarket Sniper — панель управления*\n\n"
        f"📌 *Режим:* {escape_md(mode)}\n"
        f"🎯 *Стратегия:* {escape_md(Config.ACTIVE_STRATEGY)}\n"
        f"💵 *Мин. спред:* {Config.INTRA_MIN_SPREAD_PCT}%\n"
        f"💼 *Макс. позиция:* {Config.MAX_POSITION_RISK_PCT}% баланса\n"
        f"💰 *Резерв:* ${Config.BALANCE_RESERVE_USD:.0f}\n\n"
        f"Кнопки внизу или /help — все команды."
    )
    await message.answer(text, reply_markup=get_main_keyboard())


@router.message(Command("help"))
@safe_call
async def cmd_help(message):
    text = (
        "🆘 *Команды*\n\n"
        "*Управление:*\n"
        "🚀 /start\\_bot — запустить торговлю\n"
        "🛑 /stop\\_bot — остановить торговлю\n"
        "🔥 /panic — аварийная остановка (выключатель)\n"
        "💧 /liquidate — продать весь свободный инвентарь\n\n"
        "*Информация:*\n"
        "💰 /balance — баланс на DMarket\n"
        "📊 /status — состояние и капитал\n"
        "📦 /inventory — виртуальный инвентарь\n"
        "📈 /profits — прибыль реализованная и нереализованная\n"
        "📉 /daily — сводка за день\n"
        "📋 /portfolio — обзор портфеля\n"
        "🧠 /analyze — анализ стратегии\n"
        "📊 /prices — купленные предметы и цены\n"
        "📈 /chart — график капитала\n"
        "📊 /pnl — график прибыли\n\n"
        "*Действия:*\n"
        "🧪 /test `<предмет>` — проверить арбитраж предмета\n"
        "🔍 /sell — список залежавшихся на продажу\n"
        "🎯 /sell\\_item — продать один предмет (вкл. ⭐)\n"
        "🔄 /refresh — обновить синхронизацию часов и кеши\n"
        "⏰ /clock — статус синхронизации часов\n"
        "⚙️ /settings — текущие настройки\n"
        "🧾 /errors — последние ошибки этого запуска\n"
        "🔔 /notify — отчёты и тихие часы\n"
        "✖️ /cancel — выйти из диалога /test\n"
    )
    await message.answer(text, reply_markup=get_main_keyboard())


@router.message(Command("settings"))
@router.message(F.text == "⚙️ SETTINGS")
@safe_call
async def cmd_settings(message):
    text = (
        f"⚙️ *Настройки*\n\n"
        f"*Риск:*\n"
        f"   Мин. спред: {Config.INTRA_MIN_SPREAD_PCT}%\n"
        f"   Мин. цена: ${Config.MIN_PRICE_USD}\n"
        f"   Макс. цена: ${Config.MAX_PRICE_USD}\n"
        f"   Макс. позиция: {Config.MAX_POSITION_RISK_PCT}%\n"
        f"   Макс. инвентарь: {Config.MAX_OPEN_INVENTORY} шт.\n\n"
        f"*Стратегия:*\n"
        f"   Активна: {escape_md(Config.ACTIVE_STRATEGY)}\n"
        f"   Игра: {Config.GAME_ID}\n"
        f"   Комиссия по умолчанию: {get_sell_fee_rate()*100:.1f}%\n\n"
        f"*Защиты (v12.2):*\n"
        f"   Защита от накрутки: {Config.WASH_TRADING_DETECTION}\n"
        f"   Фильтр ликвидности: {Config.USE_LIQUIDITY_FILTER}\n"
        f"   Мин. продаж (ликвидность): {Config.MIN_TOTAL_SALES}\n\n"
        f"*Режим:*\n"
        f"   DRY\\_RUN: `{Config.DRY_RUN}` {'🧪' if Config.DRY_RUN else '💸'}\n\n"
        f"💡 *Настройки меняются в .env, после этого перезапустите бота.*"
    )
    await message.answer(text, reply_markup=get_main_keyboard())
