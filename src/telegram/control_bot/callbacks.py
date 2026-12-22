"""
callbacks.py — Inline-button callback handlers (btn:start, btn:stop, etc.)

Each handler responds to a specific callback_data and re-renders the message.
v15.6: Migrated to CallbackData factory for type-safe callbacks.
v13.2: Added portfolio, daily, analyze, sell_top callbacks with logging.
"""

import logging

from aiogram import F, Router, types

from src.db.price_history import price_db

from .callback_data import MenuCallback
from .commands.views import build_daily_text, sell_top
from .formatters import (
    format_analysis,
    format_balance,
    format_inventory_summary,
    format_portfolio_summary,
    format_profits_summary,
    format_status,
)
from .keyboards import (
    get_inline_analyze_kb,
    get_inline_balance_kb,
    get_inline_daily_kb,
    get_inline_inventory_kb,
    get_inline_portfolio_kb,
    get_inline_profits_kb,
    get_inline_status_kb,
)
from .resilience import (
    ack,
    edit_text,
    fetch_balance_data,
    fetch_equity,
    press_is_fresh,
    read_db,
    safe_call,
    show_result,
    tell,
)
from .state import state

logger = logging.getLogger("TelegramControl.callbacks")
router = Router(name="telegram-control-callbacks")


@router.callback_query(MenuCallback.filter(F.action == "start"))
@safe_call
async def cb_start(callback: types.CallbackQuery):
    """Handle start button — delegates to cmd_start_bot."""
    await ack(callback)
    from .commands.control import cmd_start_bot
    if callback.message and isinstance(callback.message, types.Message):
        await cmd_start_bot(callback.message)


@router.callback_query(MenuCallback.filter(F.action == "stop"))
@safe_call
async def cb_stop(callback: types.CallbackQuery):
    """Handle stop button — delegates to cmd_stop_bot."""
    await ack(callback)
    from .commands.control import cmd_stop_bot
    if callback.message and isinstance(callback.message, types.Message):
        await cmd_stop_bot(callback.message)


@router.callback_query(MenuCallback.filter(F.action == "balance"))
@safe_call
async def cb_balance(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_balance triggered")
    await ack(callback)
    await edit_text(callback.message, "💰 Fetching balance...")
    try:
        balance, equity = await fetch_equity()
        await edit_text(callback.message, format_balance(balance, equity), get_inline_balance_kb())
    except Exception as e:
        logger.exception("cb_balance error: %s", e)
        await edit_text(callback.message, "❌ Error fetching balance. Check logs.")


@router.callback_query(MenuCallback.filter(F.action == "inventory"))
@safe_call
async def cb_inventory(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_inventory triggered")
    await ack(callback)
    idle = await read_db(price_db.get_virtual_inventory, status='idle', only_unlocked=False)
    selling = await read_db(price_db.get_virtual_inventory, status='selling')
    sold = await read_db(price_db.get_virtual_inventory, status='sold')
    text = format_inventory_summary(idle, selling, sold, top_n=5)
    await edit_text(callback.message, text, reply_markup=get_inline_inventory_kb())
    logger.debug("cb_inventory ok — idle=%d selling=%d sold=%d", len(idle), len(selling), len(sold))


@router.callback_query(MenuCallback.filter(F.action == "profits"))
@safe_call
async def cb_profits(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_profits triggered")
    await ack(callback)
    sold = await read_db(price_db.get_virtual_inventory, status='sold')
    idle = await read_db(price_db.get_virtual_inventory, status='idle', only_unlocked=True)
    text = format_profits_summary(sold, idle, [], detailed=False)
    await edit_text(callback.message, text, reply_markup=get_inline_profits_kb())
    logger.debug("cb_profits ok — sold=%d idle=%d", len(sold), len(idle))


@router.callback_query(MenuCallback.filter(F.action == "portfolio"))
@safe_call
async def cb_portfolio(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_portfolio triggered")
    await ack(callback)
    try:
        _, equity = await fetch_equity()
        sold = await read_db(price_db.get_virtual_inventory, status='sold')
        text = format_portfolio_summary(equity, sold)
        await edit_text(callback.message, text, reply_markup=get_inline_portfolio_kb())
        logger.debug("cb_portfolio ok — total=%.2f frozen=%.2f", equity["total"], equity.get("frozen", 0))
    except Exception as e:
        logger.exception("cb_portfolio error: %s", e)
        await edit_text(callback.message, "❌ Error loading portfolio. Check logs.")


@router.callback_query(MenuCallback.filter(F.action == "daily"))
@safe_call
async def cb_daily(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_daily triggered")
    await ack(callback)
    try:
        await edit_text(callback.message, await build_daily_text(), get_inline_daily_kb())
    except Exception as e:
        logger.exception("cb_daily error: %s", e)
        await edit_text(callback.message, "❌ Error loading daily briefing. Check logs.")


@router.callback_query(MenuCallback.filter(F.action == "analyze"))
@safe_call
async def cb_analyze(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_analyze triggered")
    await ack(callback)
    await edit_text(callback.message, "🧠 Running analysis...")
    try:
        from src.analytics.self_reflection import self_reflection
        report = await self_reflection.analyze_recent_trades()
        await edit_text(callback.message, format_analysis(report), get_inline_analyze_kb())
        logger.debug("cb_analyze ok — report_available=%s", bool(report))
    except Exception as e:
        logger.exception("cb_analyze error: %s", e)
        await edit_text(callback.message, "❌ Analysis failed. Check logs.")


@router.callback_query(MenuCallback.filter(F.action == "sell_top"))
@safe_call
async def cb_sell_top(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_sell_top triggered")
    if not await press_is_fresh(callback):
        return
    await tell(edit_text(callback.message, "🔍 Finding items to sell..."))
    try:
        await show_result(callback.message, await sell_top())
    except Exception as e:
        logger.exception("cb_sell_top error: %s", e)
        await edit_text(callback.message, "❌ Sell failed. Check logs.")


@router.callback_query(MenuCallback.filter(F.action == "refresh_status"))
@safe_call
async def cb_refresh_status(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_refresh_status triggered")
    await ack(callback)
    st = await state.status()
    is_running = st["is_running"]
    balance_data = await fetch_balance_data()
    text = format_status(is_running, balance_data, crashed=st["crashed"])
    await edit_text(callback.message, text, reply_markup=get_inline_status_kb(is_running))
    logger.debug("cb_refresh_status ok — running=%s", is_running)


@router.callback_query(F.data == "noop")
@safe_call
async def cb_noop(callback: types.CallbackQuery):
    """No-op for buttons that reflect state (e.g., '🟡 RUNNING' shows but does nothing)."""
    await callback.answer()


# ============================================================
# Anything no handler took. bot.py includes this router last.
# ============================================================
@router.callback_query()
@safe_call
async def cb_unknown(callback: types.CallbackQuery):
    """A button of an older version: without an answer it keeps spinning."""
    logger.info("Unknown button: %r", callback.data)
    await callback.answer("This button is outdated. Send /start", show_alert=True)


@router.message()
@safe_call
async def msg_unknown(message: types.Message):
    await message.answer("🤷 I do not know this command. See /help")
