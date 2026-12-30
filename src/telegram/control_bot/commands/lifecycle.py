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
    mode = "🧪 SIMULATION (DRY_RUN)" if Config.DRY_RUN else "💸 LIVE TRADING"
    text = (
        f"🤖 *DMarket Sniper — Control Center*\n\n"
        f"📌 *Mode:* {escape_md(mode)}\n"
        f"🎯 *Strategy:* {escape_md(Config.ACTIVE_STRATEGY)}\n"
        f"💵 *Min Spread:* {Config.INTRA_MIN_SPREAD_PCT}%\n"
        f"💼 *Max Position:* {Config.MAX_POSITION_RISK_PCT}% of balance\n"
        f"💰 *Reserve:* ${Config.BALANCE_RESERVE_USD:.0f}\n\n"
        f"Use the buttons below or type /help for all commands."
    )
    await message.answer(text, reply_markup=get_main_keyboard())


@router.message(Command("help"))
@safe_call
async def cmd_help(message):
    text = (
        "🆘 *Available Commands*\n\n"
        "*Control:*\n"
        "🚀 /start\\_bot — Start the sniping loop\n"
        "🛑 /stop\\_bot — Stop the sniping loop\n"
        "🔥 /panic — Emergency stop (kill switch)\n"
        "💧 /liquidate — Sell ALL unlocked inventory\n\n"
        "*Info:*\n"
        "💰 /balance — Real DMarket balance\n"
        "📊 /status — Bot state + equity\n"
        "📦 /inventory — Virtual inventory\n"
        "📈 /profits — Realized + unrealized P&L\n"
        "📉 /daily — Daily briefing\n"
        "📋 /portfolio — Portfolio overview\n"
        "🧠 /analyze — Strategy analysis\n"
        "📊 /prices — Held items (buy price)\n"
        "📈 /chart — Equity chart\n"
        "📊 /pnl — P&L chart\n\n"
        "*Actions:*\n"
        "🧪 /test `<item>` — Test arbitrage for an item\n"
        "🔍 /sell — List idle items for sale\n"
        "🎯 /sell\\_item — Sell one item (incl. ⭐)\n"
        "🔄 /refresh — Refresh clock sync + caches\n"
        "⏰ /clock — View clock sync status\n"
        "🧾 /errors — Last errors of this run\n"
        "🔔 /notify — Reports and quiet hours\n"
        "⚙️ /settings — Current configuration\n"
        "✖️ /cancel — Leave the /test dialog\n"
    )
    await message.answer(text, reply_markup=get_main_keyboard())


@router.message(Command("settings"))
@router.message(F.text == "⚙️ SETTINGS")
@safe_call
async def cmd_settings(message):
    text = (
        f"⚙️ *Configuration*\n\n"
        f"*Risk:*\n"
        f"   Min spread: {Config.INTRA_MIN_SPREAD_PCT}%\n"
        f"   Min price: ${Config.MIN_PRICE_USD}\n"
        f"   Max price: ${Config.MAX_PRICE_USD}\n"
        f"   Max position: {Config.MAX_POSITION_RISK_PCT}%\n"
        f"   Max inventory: {Config.MAX_OPEN_INVENTORY} items\n\n"
        f"*Strategy:*\n"
        f"   Active: {escape_md(Config.ACTIVE_STRATEGY)}\n"
        f"   Game: {Config.GAME_ID}\n"
        f"   Default fee: {get_sell_fee_rate()*100:.1f}%\n\n"
        f"*v12.2 Defenses:*\n"
        f"   Wash trading: {Config.WASH_TRADING_DETECTION}\n"
        f"   Liquidity filter: {Config.USE_LIQUIDITY_FILTER}\n"
        f"   Min sales (liquidity): {Config.MIN_TOTAL_SALES}\n\n"
        f"*Mode:*\n"
        f"   DRY\\_RUN: `{Config.DRY_RUN}` {'🧪' if Config.DRY_RUN else '💸'}\n\n"
        f"💡 *Edit .env to change settings, then restart bot.*"
    )
    await message.answer(text, reply_markup=get_main_keyboard())
