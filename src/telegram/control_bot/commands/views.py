"""
views.py — Read-only info commands: balance, status, inventory, profits,
portfolio, daily briefing, analysis, prices, sell-top.

v13.2: Added portfolio, daily, analyze, prices, sell-top with logging.
"""

from __future__ import annotations

import asyncio
import io
import logging
import time

from aiogram import F, Router
from aiogram.filters import Command

from src.db.price_history import price_db

from ..formatters import (
    code_md,
    format_analysis,
    format_balance,
    format_daily_summary,
    format_inventory_summary,
    format_portfolio_summary,
    format_profits_summary,
    trades_of_the_bot,
    format_status,
)
from ..keyboards import (
    BTN_ANALYZE,
    BTN_DAILY,
    BTN_MORE,
    BTN_PORTFOLIO,
    BTN_PRICES,
    BTN_SELL_TOP,
    get_confirm_sell_top_kb,
    get_inline_analyze_kb,
    get_inline_balance_kb,
    get_inline_daily_kb,
    get_inline_inventory_kb,
    get_inline_more_kb,
    get_inline_portfolio_kb,
    get_inline_profits_kb,
    get_inline_status_kb,
)
from ..resilience import (
    SALE_LOCK,
    SALE_RUNNING,
    dmarket_client,
    fetch_balance_data,
    fetch_equity,
    read_db,
    safe_call,
    tell,
)
from ..state import state

logger = logging.getLogger("TelegramControl.commands.views")
router = Router(name="telegram-control-views")


# ============================================================
# Info: balance / status / inventory / profits
# ============================================================
@router.message(Command("balance"))
@router.message(F.text == "💰 BALANCE")
@safe_call
async def cmd_balance(message):
    logger.info("cmd_balance by user %s", message.from_user.id)
    balance, equity = await fetch_equity()
    await message.answer(format_balance(balance, equity), reply_markup=get_inline_balance_kb())


@router.message(Command("status"))
@router.message(F.text == "📊 STATUS")
@safe_call
async def cmd_status(message):
    logger.info("cmd_status by user %s", message.from_user.id)
    st = await state.status()
    is_running = st["is_running"]
    balance_data = await fetch_balance_data()
    await message.answer(
        format_status(
            is_running, balance_data, crashed=st["crashed"], buy_halt=st["buy_halt"],
            cycle=st["cycle"], cycle_stale=st["cycle_stale"],
        ),
        reply_markup=get_inline_status_kb(is_running),
    )
    logger.debug("cmd_status ok — running=%s", is_running)


@router.message(Command("inventory"))
@router.message(F.text == "📦 INVENTORY")
@safe_call
async def cmd_inventory(message):
    logger.info("cmd_inventory by user %s", message.from_user.id)
    idle = await read_db(price_db.get_virtual_inventory, status="idle", only_unlocked=False)
    selling = await read_db(price_db.get_virtual_inventory, status="selling")
    sold = await read_db(price_db.get_virtual_inventory, status="sold")
    await message.answer(
        format_inventory_summary(idle, selling, sold),
        reply_markup=get_inline_inventory_kb(),
    )
    logger.debug("cmd_inventory ok — idle=%d selling=%d sold=%d", len(idle), len(selling), len(sold))


@router.message(Command("profits"))
@router.message(F.text == "📈 PROFITS")
@safe_call
async def cmd_profits(message):
    logger.info("cmd_profits by user %s", message.from_user.id)
    sold = await read_db(price_db.get_virtual_inventory, status="sold")
    idle = await read_db(price_db.get_virtual_inventory, status="idle")
    on_sale = [it for st in ("listed", "selling") for it in await read_db(price_db.get_virtual_inventory, status=st)]
    await message.answer(
        format_profits_summary(sold, idle, on_sale, detailed=True),
        reply_markup=get_inline_profits_kb(),
    )
    logger.debug("cmd_profits ok — sold=%d idle=%d", len(sold), len(idle))


# ============================================================
# Portfolio / Daily / Analyze
# ============================================================
@router.message(Command("portfolio"))
@router.message(F.text == BTN_PORTFOLIO)
@safe_call
async def cmd_portfolio(message):
    logger.info("cmd_portfolio by user %s", message.from_user.id)
    _, equity = await fetch_equity()
    sold = await read_db(price_db.get_virtual_inventory, status="sold")
    await message.answer(
        format_portfolio_summary(equity, sold),
        reply_markup=get_inline_portfolio_kb(),
    )
    logger.debug("cmd_portfolio ok — total=%.2f frozen=%.2f",
                  equity["total"], equity.get("frozen", 0))


async def build_daily_text() -> str:
    """Daily briefing for /daily and btn:daily; without DMarket the equity is N/A."""
    sold_today = trades_of_the_bot(await read_db(price_db.get_recent_sales, time.time() - 86400))
    profits = [it["profit"] or 0 for it in sold_today]
    equity = await read_db(price_db.get_total_equity, 0.0)
    total = None
    try:
        _, equity = await fetch_equity()
        total = equity["total"]
    except Exception as e:
        logger.warning("daily: balance is not available: %s", e)
    return format_daily_summary(
        sum(profits), len(profits), sum(p > 0 for p in profits),
        total, equity["assets"], equity.get("frozen", 0),
    )


@router.message(Command("daily"))
@router.message(F.text == BTN_DAILY)
@safe_call
async def cmd_daily(message):
    logger.info("cmd_daily by user %s", message.from_user.id)
    await message.answer(await build_daily_text(), reply_markup=get_inline_daily_kb())


@router.message(Command("analyze"))
@router.message(F.text == BTN_ANALYZE)
@safe_call
async def cmd_analyze(message):
    logger.info("cmd_analyze by user %s", message.from_user.id)
    await tell(message.answer("⏳ Считаю…"))
    from src.analytics.self_reflection import self_reflection
    report = await self_reflection.analyze_recent_trades()
    await message.answer(format_analysis(report), reply_markup=get_inline_analyze_kb())
    logger.debug("cmd_analyze ok — report=%s", bool(report))


# ============================================================
# Sell-Top
# ============================================================
SELL_TOP_CONFIRM = (
    "🔍 *SELL-TOP*\n\n"
    "Выставить на продажу до 5 невыставленных предметов по текущим ценам?\n"
    "Эксклюзивные предметы не выставляются."
)


def sell_blocked_text() -> str | None:
    """The drawdown-freeze notice when selling is blocked, None otherwise (same gate as main pipeline)."""
    risk = getattr(state.sniping_loop, "risk", None) if state.sniping_loop else None
    if risk is None:
        return None
    risk_state = risk.get_state()
    if not risk_state.drawdown_freeze_active:
        return None
    return (
        "⚠️ *Заморозка просадки активна*\n\n"
        f"Текущая просадка: {risk_state.current_drawdown_pct:.1f}%\n"
        "Продажа заблокирована на время восстановления после просадки.\n"
        "Бот продаст сам, когда будет достигнут порог восстановления."
    )


async def sell_top() -> str:
    """List up to 5 idle items and return the text to show. Runs after «Yes» of the SELL-TOP confirmation."""
    blocked = sell_blocked_text()  # checked again: the freeze may start while the dialog is open
    if blocked:
        return blocked
    if SALE_LOCK.locked():
        return SALE_RUNNING
    from src.core.resale_pipeline import ResalePipeline
    async with SALE_LOCK, dmarket_client() as client:
        pipeline = ResalePipeline(client)
        result = await pipeline.sell_inventory_items(max_items=5)
    listed_count = len(result) if isinstance(result, list) else (result if isinstance(result, int) else 0)
    logger.info("sell_top ok — listed=%s", result)
    no_price = [f"{code_md(title)}: {reason}" for title, reason in dict.fromkeys(pipeline.no_price)]
    skipped = "Не выставлены:\n" + "\n".join(no_price[:10])
    if len(no_price) > 10:
        skipped += f"\nи ещё {len(no_price) - 10}"
    if listed_count > 0:
        text = f"🔍 *Продажа выполнена*\n\nНа продажу выставлено предметов: {listed_count}."
        return f"{text}\n\n{skipped}" if no_price else text
    if no_price:
        return f"🔍 *Продажа*\n\n{skipped}"
    return "🔍 *Продажа* — нет предметов для выставления или все заблокированы торговой блокировкой."


@router.message(Command("sell"))
@router.message(F.text == BTN_SELL_TOP)
@safe_call
async def cmd_sell_top(message):
    """Ask first: the button lists real items, a stray press must not sell (owner decision 2026-12-22)."""
    logger.info("cmd_sell_top by user %s", message.from_user.id)
    blocked = sell_blocked_text()
    if blocked:
        await message.answer(blocked)
        return
    await message.answer(SELL_TOP_CONFIRM, reply_markup=get_confirm_sell_top_kb())


@router.message(F.text == BTN_MORE)
@safe_call
async def cmd_more(message):
    """The ➕ button: commands that have no button of their own."""
    await message.answer("➕ *More actions*", reply_markup=get_inline_more_kb())


# ============================================================
# Prices — Oracle price check for held items
# ============================================================
@router.message(Command("prices"))
@router.message(F.text == BTN_PRICES)
@safe_call
async def cmd_prices(message):
    logger.info("cmd_prices by user %s", message.from_user.id)
    idle = await read_db(price_db.get_virtual_inventory, status="idle", only_unlocked=False)
    if not idle:
        await message.answer("📊 *Инвентарь* — предметов нет.")
        return
    text = "📊 *Удерживаемые предметы*\n\n"
    for it in list(idle)[:10]:
        title = it["hash_name"]
        buy_price = it.get("buy_price", 0)
        text += f"{code_md(title[:30])}\n  Покупка: ${buy_price:.2f}\n"
    await message.answer(text)
    logger.debug("cmd_prices ok — listed %d items", len(idle[:10]))


# ============================================================
# Charts (v14.5)
# ============================================================
_CHART_LOCK = asyncio.Lock()  # pyplot is not made for two threads at once


async def _draw(name: str) -> io.BytesIO | None:
    """Draw a chart of src.utils.charts in a thread: matplotlib is slow to load and to draw."""

    def draw() -> io.BytesIO | None:
        from src.utils import charts

        return getattr(charts, name)(days=30)

    async with _CHART_LOCK:
        return await asyncio.to_thread(draw)


@router.message(Command("chart"))
@router.message(F.text == "📈 CHART")
@safe_call
async def cmd_chart(message):
    """Send equity curve chart."""
    buf = await _draw("generate_equity_chart")
    if buf is None:
        await message.answer("📈 Пока недостаточно данных для графика капитала. Нужна история сделок.")
        return
    from aiogram.types import BufferedInputFile
    await message.answer_photo(
        BufferedInputFile(buf.read(), "equity_chart.png"),
        caption="📈 *Кривая капитала* (30 дней)",
    )


@router.message(Command("pnl"))
@router.message(F.text == "📊 PNL")
@safe_call
async def cmd_pnl_chart(message):
    """Send daily P&L chart."""
    buf = await _draw("generate_pnl_chart")
    if buf is None:
        await message.answer("📊 Пока недостаточно истории прибыли и убытков.")
        return
    from aiogram.types import BufferedInputFile
    await message.answer_photo(
        BufferedInputFile(buf.read(), "pnl_chart.png"),
        caption="📊 *Прибыль и убыток по дням* (30 дней)",
    )


# ============================================================
# Live Shadow (v14.5)
# ============================================================
@router.message(Command("shadow"))
@safe_call
async def cmd_shadow(message):
    """Show live shadow trading status + real-vs-shadow comparison."""
    from src.core.live_shadow import live_shadow

    if not live_shadow.enabled:
        await message.answer("🕶️ *Теневой режим выключен.* Включите его: `LIVE_SHADOW_ENABLED=true` в `.env`")
        return

    status = live_shadow.get_status()
    if not status["cycles"]:
        # Nothing calls live_shadow.feed_cycle: zeros here would look like a result
        await message.answer(
            "🕶️ *Теневая торговля: данных нет.* Она не подключена к торговому циклу, "
            "поэтому сравнивать пока не с чем."
        )
        return
    text = (
        f"🕶️ *Теневая торговля (live shadow)*\n\n"
        f"Циклов: {status['cycles']} | Баланс: ${status['balance']:.2f}\n"
        f"Капитал всего: ${status['total_equity']:.2f}\n"
        f"Прибыль теневой торговли: ${status['total_pnl']:+.2f} "
        f"(ROI {status['roi_pct']:+.1f}%)\n"
        f"Просадка: {status['drawdown_pct']:.1f}%\n"
        f"Сделок: {status['total_trades']} | Доля прибыльных: {status['win_rate']:.0f}%\n"
        f"Средняя прибыль: ${status['avg_profit']:.2f} | "
        f"Средний убыток: ${status['avg_loss']:.2f}\n\n"
        f"📦 Позиции: держим={status['positions']['idle']} | "
        f"продаётся={status['positions']['selling']} | "
        f"продано={status['positions']['sold']}"
    )
    await message.answer(text)
