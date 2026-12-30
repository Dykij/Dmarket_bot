"""
test.py — /test flow with FSM (StatesGroup + receive + cancel + do_test).

Runs an arbitrage test for a given item by querying DMarket data.
Uses aiogram FSM to ask the user for the item name if they pressed
the button instead of using `/test <name>` directly.
"""

from __future__ import annotations

import contextlib
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core.target_sniping.item_utils import get_item_title
from src.core.target_sniping.scanner import CHEAPEST_FIRST
from src.utils.fee_utils import get_total_fee_rate, sale_time_after_lock
from src.utils.units import cents_to_usd

from ..formatters import code_md
from ..keyboards import BTN_TEST, get_main_keyboard
from ..resilience import retry_async, safe_call

logger = logging.getLogger("TelegramControl.commands.test")
router = Router(name="telegram-control-test")

MAX_ITEM_NAME = 200  # CS2 names are shorter; the name is repeated in the answer (Telegram: 4096)


# ============================================================
# FSM for /test flow
# ============================================================
class TestItemFSM(StatesGroup):
    """FSM for /test flow when user pressed button (not typed /test <item>)."""

    waiting_for_item = State()


# ============================================================
# Test item (with FSM)
# ============================================================
@router.message(Command("test"))
@safe_call
async def cmd_test(message, state: FSMContext | None = None):
    """If called with /test <item>, run it; otherwise enter FSM to ask for name."""
    if message.text and message.text.startswith("/test"):
        args = message.text.split(maxsplit=1)
        if len(args) < 2:
            await message.answer(
                "🧪 *Проверка арбитража*\n\n"
                "Как пользоваться: `/test <название>`\n"
                "Пример: `/test AK-47 | Redline (Field-Tested)`\n\n"
                "Или просто пришлите название предмета:"
            )
            if state:
                await state.set_state(TestItemFSM.waiting_for_item)
            return
        item_name = args[1].strip()
    else:
        # User pressed the button — ask for the name
        await message.answer(
            "🧪 *Проверка арбитража*\n\n"
            "Пришлите название предмета для проверки, например:\n"
            "`AK-47 | Redline (Field-Tested)`"
        )
        if state:
            await state.set_state(TestItemFSM.waiting_for_item)
        return

    await _do_test(message, item_name)

@router.message(F.text == BTN_TEST)
@safe_call
async def cmd_test_btn(message, state: FSMContext):
    """Button handler — enter FSM immediately."""
    await message.answer(
        "🧪 *Проверка арбитража*\n\n"
        "Пришлите название предмета для проверки, например:\n"
        "`AK-47 | Redline (Field-Tested)`"
    )
    await state.set_state(TestItemFSM.waiting_for_item)


@router.message(Command("cancel"))
@safe_call
async def cmd_cancel(message, state: FSMContext):
    await state.clear()
    await message.answer("✅ Отменено.", reply_markup=get_main_keyboard())


# Commands go to their own handlers, not into the dialog
@router.message(TestItemFSM.waiting_for_item, ~F.text.startswith("/"))
@safe_call
async def cmd_test_receive(message, state: FSMContext):
    """Receive item name after the user pressed the button or /test without args."""
    item_name = (message.text or "").strip()
    if not item_name:
        await message.answer("❌ Пустое название. Пришлите название или /cancel.")
        return
    await state.clear()
    await _do_test(message, item_name)


async def _do_test(message, item_name: str) -> None:
    """Run the actual arbitrage test (DMarket data only)."""
    if len(item_name) > MAX_ITEM_NAME:
        await message.answer(f"❌ Название слишком длинное (больше {MAX_ITEM_NAME} символов).")
        return
    safe_name = code_md(item_name)
    await message.answer(f"⏳ Проверяю {safe_name}...")

    from ..resilience import get_dmarket_secret
    client = DMarketAPIClient(Config.PUBLIC_KEY, get_dmarket_secret())  # type: ignore[arg-type]
    try:
        market = await retry_async(
            lambda: client.get_market_items_v2(
                Config.GAME_ID, limit=100, title=item_name, **CHEAPEST_FIRST
            ),
            operation="test.market",
        )
        found = next(
            (
                it
                # Spec v2.0.0: {items: [{attributes: {title}, priceCents}]} (fetched 2026-12-10)
                for it in (market.get("items") or market.get("objects") or [])
                if get_item_title(it).lower() == item_name.lower()
            ),
            None,
        )

        if not found:
            await message.answer(f"❌ {safe_name} не найден на DMarket.")
            return

        item_name = get_item_title(found)  # the exact spelling: prices are keyed by it
        dm_price = cents_to_usd(found.get("priceCents", 0) or found.get("price", {}).get("USD", 0))
        agg = await retry_async(
            lambda: client.get_aggregated_prices(Config.GAME_ID, [item_name]),
            operation="test.agg",
        )
        ag = agg.get(item_name, {})

        best_ask = ag.get("best_ask", 0.0)
        best_bid = ag.get("best_bid", 0.0)
        spread = ((best_bid - best_ask) / best_ask * 100) if best_ask > 0 else 0

        text = (
            f"🧪 *Проверка арбитража:* {safe_name}\n\n"
            f"📉 *DMarket:*\n"
            f"   Самое дешёвое предложение: `${dm_price:.2f}`\n"
            f"   Лучшая цена продажи (ask): `${best_ask:.2f}`\n"
            f"   Лучший спрос (bid): `${best_bid:.2f}`\n"
            f"   Spread: `{spread:+.1f}%`\n\n"
        )

        fee = get_total_fee_rate(item_name, best_bid, sale_time_after_lock())
        est_profit = (best_bid - 0.01) * (1 - fee) - best_ask
        if best_ask > 0 and est_profit > 0:
            text += f"✅ *Выгодно:* прибыль после комиссии {fee:.0%}!\n"
            text += f"   Оценка чистой прибыли: `${est_profit:+.2f}` с предмета"
        elif best_bid > best_ask:
            text += f"⚠️ *На грани:* спред не покрывает комиссию {fee:.0%}"
        else:
            text += "❌ *Невыгодно:* спред не положительный"

        await message.answer(text)
    finally:
        with contextlib.suppress(Exception):
            await client.close()
