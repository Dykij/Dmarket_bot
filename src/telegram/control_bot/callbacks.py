"""
callbacks.py — Inline-button callback handlers (btn:start, btn:stop, etc.)

Each handler responds to a specific callback_data and re-renders the message.
v15.6: Migrated to CallbackData factory for type-safe callbacks.
v13.2: Added portfolio, daily, analyze, sell_top callbacks with logging.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import F, Router, types

from src.db.price_history import price_db

from .callback_data import ConfirmCallback, MenuCallback
from .commands.views import SELL_TOP_CONFIRM, build_daily_text, sell_blocked_text, sell_top
from .formatters import (
    format_analysis,
    format_balance,
    format_inventory_summary,
    format_portfolio_summary,
    format_profits_summary,
    format_status,
)
from .keyboards import (
    get_confirm_sell_top_kb,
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
    """Handle start button — the same as /start_bot."""
    await ack(callback)
    from .commands.control import start_bot
    if callback.message and isinstance(callback.message, types.Message):
        await start_bot(callback.message, callback.from_user.id)


@router.callback_query(MenuCallback.filter(F.action == "stop"))
@safe_call
async def cb_stop(callback: types.CallbackQuery):
    """Handle stop button — the same as /stop_bot."""
    await ack(callback)
    from .commands.control import stop_bot
    if callback.message and isinstance(callback.message, types.Message):
        await stop_bot(callback.message, callback.from_user.id)


@router.callback_query(MenuCallback.filter(F.action == "balance"))
@safe_call
async def cb_balance(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_balance triggered")
    await ack(callback)
    await edit_text(callback.message, "💰 Получаю баланс...")
    try:
        balance, equity = await fetch_equity()
        await edit_text(callback.message, format_balance(balance, equity), get_inline_balance_kb())
    except Exception as e:
        logger.exception("cb_balance error: %s", e)
        await edit_text(callback.message, "❌ Не удалось получить баланс. Подробности в логе.")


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
    idle = await read_db(price_db.get_virtual_inventory, status='idle')
    on_sale = [it for st in ("listed", "selling") for it in await read_db(price_db.get_virtual_inventory, status=st)]
    text = format_profits_summary(sold, idle, on_sale, detailed=False)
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
        await edit_text(callback.message, "❌ Не удалось загрузить портфель. Подробности в логе.")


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
        await edit_text(callback.message, "❌ Не удалось загрузить сводку. Подробности в логе.")


@router.callback_query(MenuCallback.filter(F.action == "analyze"))
@safe_call
async def cb_analyze(callback: types.CallbackQuery):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_analyze triggered")
    await ack(callback)
    await edit_text(callback.message, "🧠 Считаю анализ...")
    try:
        from src.analytics.self_reflection import self_reflection
        report = await self_reflection.analyze_recent_trades()
        await edit_text(callback.message, format_analysis(report), get_inline_analyze_kb())
        logger.debug("cb_analyze ok — report_available=%s", bool(report))
    except Exception as e:
        logger.exception("cb_analyze error: %s", e)
        await edit_text(callback.message, "❌ Анализ не удался. Подробности в логе.")


@router.callback_query(MenuCallback.filter(F.action == "sell_top"))
@safe_call
async def cb_sell_top(callback: types.CallbackQuery):
    """A sell_top button of an older message: it asks first, like SELL-TOP and /sell."""
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_sell_top triggered")
    await ack(callback)
    blocked = sell_blocked_text()
    if blocked:
        await edit_text(callback.message, blocked)
        return
    await edit_text(callback.message, SELL_TOP_CONFIRM, get_confirm_sell_top_kb())


@router.callback_query(ConfirmCallback.filter((F.action == "yes") & (F.context == "sell_top")))
@safe_call
async def cb_sell_top_confirm(callback: types.CallbackQuery):
    """«Yes» of the SELL-TOP confirmation: list up to 5 idle items."""
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_sell_top_confirm by user %s", callback.from_user.id)
    if not await press_is_fresh(callback):
        return
    await tell(edit_text(callback.message, "🔍 Ищу предметы для продажи..."))  # also removes the buttons
    try:
        await show_result(callback.message, await sell_top())
    except Exception as e:
        logger.exception("cb_sell_top_confirm error: %s", e)
        await edit_text(callback.message, "❌ Продажа не удалась. Подробности в логе.")


@router.callback_query(ConfirmCallback.filter((F.action == "no") & (F.context == "sell_top")))
@safe_call
async def cb_sell_top_cancel(callback: types.CallbackQuery):
    await ack(callback)
    if callback.message is not None and isinstance(callback.message, types.Message):
        await edit_text(callback.message, "❌ Продажа отменена.")


# ============================================================
# ➕ ЕЩЁ menu: each button runs the command of the same name in the chat
# ============================================================
def _more_command(name: str) -> Callable[[types.Message], Awaitable[Any]]:
    """The handler of a command of the ➕ menu (imported late: commands import this module's peers)."""
    from .commands import control, lifecycle, views

    return {
        "chart": views.cmd_chart,
        "pnl": views.cmd_pnl_chart,
        "shadow": views.cmd_shadow,
        "help": lifecycle.cmd_help,
        "liquidate": control.cmd_liquidate,  # shows its own confirmation, sells nothing by itself
    }[name]


@router.callback_query(MenuCallback.filter(F.action.in_({"chart", "pnl", "shadow", "help", "liquidate"})))
@safe_call
async def cb_more(callback: types.CallbackQuery, callback_data: MenuCallback):
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return
    logger.info("cb_more %s by user %s", callback_data.action, callback.from_user.id)
    await ack(callback)
    await _more_command(callback_data.action)(callback.message)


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
    text = format_status(
        is_running, balance_data, crashed=st["crashed"], buy_halt=st["buy_halt"],
        cycle=st["cycle"], cycle_stale=st["cycle_stale"],
    )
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
    await callback.answer("Кнопка устарела. Отправьте /start", show_alert=True)


@router.message()
@safe_call
async def msg_unknown(message: types.Message):
    await message.answer("🤷 Не знаю такой команды. Список: /help")
