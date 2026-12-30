"""
control.py — Start/stop/panic (bot lifecycle control).

Handles the commands that change the bot's running state, including
the kill-switch that cancels all DMarket offers.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.config import Config
from src.telegram.control_bot.commands.panic_offers import (  # noqa: F401
    _cancel_all_offers,
    _delete_offers_in_chunks,
    _fetch_all_offers_for_panic,
    _format_panic_report,
)

from ..callback_data import ConfirmCallback
from ..formatters import escape_md
from ..keyboards import BTN_PANIC, BTN_START, BTN_STOP
from ..resilience import SALE_LOCK, SALE_RUNNING, press_is_fresh, safe_call, show_result, tell
from ..state import remember_trading, state

logger = logging.getLogger("TelegramControl.commands.control")
router = Router(name="telegram-control-control")


# ============================================================
# Control: start/stop/panic
# ============================================================
@router.message(Command("start_bot"))
@router.message(F.text == BTN_START)
@safe_call
async def cmd_start_bot(message):
    await start_bot(message, message.from_user.id)


async def start_bot(message: types.Message, user_id: int) -> None:
    """Start the loop. ``user_id``: who pressed; under a button ``message`` is the bot's own."""
    started = await state.start()
    if not started:
        await message.answer("⚠️ *Бот уже работает!*\nОстановить: /stop\\_bot.")
        return
    await remember_trading(True)
    mode = "🧪 SIMULATION" if Config.DRY_RUN else "💸 LIVE"
    await message.answer(
        f"✅ *Торговля запущена.* Режим: {mode}\n\n"
        f"Стратегия: {escape_md(Config.ACTIVE_STRATEGY)}\n"
        f"Игра: {Config.GAME_ID}\n"
        f"Интервал сканирования: {Config.SCAN_INTERVAL} с\n\n"
        f"Ход работы — кнопка 📊 STATUS."
    )
    logger.info(f"Bot started by admin {user_id}")


@router.message(Command("stop_bot"))
@router.message(F.text == BTN_STOP)
@safe_call
async def cmd_stop_bot(message):
    await stop_bot(message, message.from_user.id)


async def stop_bot(message: types.Message, user_id: int) -> None:
    """Stop the loop. ``user_id``: see start_bot."""
    stopped = await state.stop()
    await remember_trading(False)
    if not stopped:
        await message.answer("⚠️ *Бот не работает.*")
        return
    await message.answer(
        "🛑 *Торговля остановлена.*\n\n"
        "Активные заявки остаются на DMarket: при необходимости отмените их вручную."
    )
    logger.info(f"Bot stopped by admin {user_id}")


@router.message(Command("panic"))
@router.message(F.text == BTN_PANIC)
@safe_call
async def cmd_panic(message):
    # In the background: with Telegram unreachable the bot must still stop, and at once
    announced = asyncio.create_task(tell(message.answer(
        "🔥 *ПАНИКА ЗАПУЩЕНА*\n"
        "Останавливаю бота и отменяю все предложения..."
    )))

    # 1. Stop sniping task, close and reset running client in state.py (re-creation handled in _cancel_all_offers if needed)
    stop_ok = "no"
    try:
        await state.stop()
        stop_ok = "yes"
    except Exception:
        logger.exception("PANIC: state.stop() failed")
        stop_ok = "no"

    # 2. Cancel all offers
    counts = {
        "confirmed": 0,
        "failed": 0,
        "unconfirmed": 0,
        "unknown": 0,
        "not_sent": 0,
        "simulated": 0,
        "failure_codes": "-",
    }
    skipped_no_id = 0
    list_complete = "no"

    try:
        counts, skipped_no_id, list_complete = await _cancel_all_offers()
    except Exception:
        logger.exception("PANIC: _cancel_all_offers failed unexpectedly")
    await remember_trading(False)

    logger.warning(
        "PANIC result: stop_ok=%s list_complete=%s skipped_no_id=%s %s",
        stop_ok, list_complete, skipped_no_id, counts,
    )
    await announced

    confirmed = counts["confirmed"]
    is_empty_full = (
        confirmed == 0
        and list_complete == "yes"
        and counts["failed"] == 0
        and counts["unconfirmed"] == 0
        and counts["unknown"] == 0
        and counts["not_sent"] == 0
        and counts["simulated"] == 0
        and skipped_no_id == 0
    )

    if confirmed > 0:
        await tell(message.answer(f"🗑 Отменено предложений: {confirmed}."))
    elif is_empty_full:
        await tell(message.answer("✅ Активных предложений не найдено."))

    report_text = _format_panic_report(
        scope=Config.GAME_ID,
        stop_ok=stop_ok,
        counts=counts,
        list_complete=list_complete,
        skipped_no_id=skipped_no_id,
    )
    await message.answer(report_text, parse_mode=None)

    is_safe = (
        list_complete == "yes"
        and stop_ok == "yes"
        and counts["failed"] == 0
        and counts["unconfirmed"] == 0
        and counts["unknown"] == 0
        and counts["not_sent"] == 0
        and counts["simulated"] == 0
        and skipped_no_id == 0
    )

    if is_safe:
        await message.answer("🔥 *Паника завершена: отмена подтверждена DMarket.*")
    else:
        await message.answer(
            "⚠️ ПАНИКА: отмена НЕ подтверждена DMarket. Проверьте аккаунт вручную!"
        )

    logger.warning(f"PANIC executed by admin {message.from_user.id}")


# ============================================================
# Liquidate: sell all unlocked inventory at market bid
# ============================================================
@router.message(Command("liquidate"))
@safe_call
async def cmd_liquidate(message):
    """Show confirmation dialog before force-selling ALL unlocked inventory."""
    if state.client is None:
        await message.answer("❌ Бот не запущен. Сначала запустите его: /start\\_bot")
        return

    from src.core.target_sniping.position_guard import (
        _get_price_db,
        _run_db,
        liquidation_candidates,
        owner_items,
    )

    candidates = await _run_db(_get_price_db(), liquidation_candidates)
    own_count = len(await _run_db(_get_price_db(), owner_items))
    own_line = f"Свои предметы (цена покупки неизвестна), не продаются: {own_count}" if own_count else ""
    if not candidates:
        await message.answer(f"💧 *Ликвидация* — разблокированных предметов в инвентаре нет.\n{own_line}".rstrip())
        return

    ordinary = [item for item in candidates if not item.get("exclusive")]
    exclusive = [item for item in candidates if item.get("exclusive")]  # sel3:cand-excl-count

    def cost(items: list[dict[str, Any]]) -> float:
        return sum(float(item.get("buy_price", 0)) for item in items)

    names_text = "\n".join(
        f"  • {'⭐ ' if item.get('exclusive') else ''}`{str(item.get('hash_name', '?')).replace('`', chr(39))}`"
        for item in (ordinary + exclusive)[:5]
    )
    if len(candidates) > 5:
        names_text += f"\n  ... и ещё {len(candidates) - 5}"

    def button(text: str, action: str, context: str) -> list[InlineKeyboardButton]:
        return [InlineKeyboardButton(text=text, callback_data=ConfirmCallback(action=action, context=context).pack())]

    rows = []
    if ordinary:
        rows.append(button(f"✅ Продать обычные ({len(ordinary)})", "yes", "liquidate"))
    if exclusive:
        rows.append(button(f"⭐ Продать всё, включая ⭐ ({len(candidates)})", "yes", "liquidate_all"))
    rows.append(button("❌ Отмена", "no", "liquidate"))

    excl_text = (
        f"⭐ Эксклюзивные (храним всегда): *{len(exclusive)}*, себестоимость *${cost(exclusive):.2f}*\n"
        "Их купили дороже, но лучшая цена на покупку платит только за обычную копию. "
        "Продаются только кнопкой ⭐.\n"
        if exclusive else ""
    )
    await message.answer(
        f"⚠️ *ПОДТВЕРЖДЕНИЕ ЛИКВИДАЦИИ*\n\n"
        f"Обычные предметы: *{len(ordinary)}*, себестоимость *${cost(ordinary):.2f}*\n"
        + excl_text
        + (f"{own_line}\n" if own_line else "")
        + f"\nПредметы:\n{names_text}\n\n"
        f"Предметы будут выставлены по лучшей цене на покупку. Действие *необратимо*.\n"
        f"Подтвердить?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


def _liquidation_report(result: dict[str, Any]) -> str:
    """What the owner sees: offers, not money received, and items whose fate is not known."""
    unknown = result.get("unknown") or []
    text = (
        f"{'⚠️' if unknown else '💧'} *Ликвидация: итог*\n\n"
        f"Выставлено или продано: {result['liquidated']}\n"
        f"Из них exclusive: {result.get('exclusive', 0)}\n"
        f"Пропущено ⭐ exclusive: {result.get('skipped_exclusive', 0)}\n"
        f"Сумма по ценам продажи, до комиссии: ${result['total_value']:.2f}\n"
        f"Пропущено, нет заявок: {result.get('skipped_no_price', 0)}\n"
        f"Не удалось: {result['errors']}"
    )
    if unknown:
        names = "\n".join("  • `" + str(n).replace("`", "'") + "`" for n in unknown[:10])
        more = f"\n  ... и ещё {len(unknown) - 10}" if len(unknown) > 10 else ""
        text += (
            f"\n\n*Исход неизвестен: {len(unknown)}*\n{names}{more}\n"
            "DMarket не подтвердил эти предметы, предложения могли создаться. "
            "Проверьте свои предложения на DMarket, прежде чем повторять."
        )
    return text


@router.callback_query(ConfirmCallback.filter((F.action == "yes") & F.context.in_({"liquidate", "liquidate_all"})))
@safe_call
async def cb_liquidate_confirm(callback: types.CallbackQuery, callback_data: ConfirmCallback):
    """Execute liquidation after confirmation; exclusive items only by their own button."""
    if callback.message is None or not isinstance(callback.message, types.Message):
        await callback.answer()
        return

    if not await press_is_fresh(callback):
        return

    if state.client is None:
        await callback.message.edit_text("❌ Клиент бота недоступен. Сначала запустите бота.")
        return

    if SALE_LOCK.locked():  # a second press, or the button of a second dialog
        await callback.message.answer(SALE_RUNNING)
        return
    async with SALE_LOCK:
        await _liquidate(callback, callback.message, include_exclusive=callback_data.context == "liquidate_all")


async def _liquidate(callback: types.CallbackQuery, message: types.Message, include_exclusive: bool) -> None:
    """Sell and show the outcome. The caller holds SALE_LOCK."""
    what = "весь разблокированный инвентарь, включая ⭐," if include_exclusive else "разблокированный инвентарь без ⭐"
    # Also removes the buttons
    await tell(message.edit_text(f"💧 *ЛИКВИДАЦИЯ ИДЁТ*\nПродаю {what} по лучшей цене на покупку..."))

    from src.core.target_sniping.position_guard import _PositionGuardMixin
    guard = _PositionGuardMixin()
    guard.client = state.client

    try:
        result = await guard.emergency_liquidate_all(Config.GAME_ID, include_exclusive=include_exclusive)
    except Exception:
        logger.exception("Liquidation failed")
        await show_result(message, "❌ Ликвидация не удалась. Подробности в логе.")
        return

    logger.warning(f"LIQUIDATION executed by admin {callback.from_user.id}: {result}")
    await show_result(message, _liquidation_report(result))


@router.callback_query(ConfirmCallback.filter((F.action == "no") & (F.context == "liquidate")))
@safe_call
async def cb_liquidate_cancel(callback: types.CallbackQuery):
    """Cancel liquidation."""
    if callback.message is not None and isinstance(callback.message, types.Message):
        await callback.message.edit_text("❌ Ликвидация отменена.")
    await callback.answer()
