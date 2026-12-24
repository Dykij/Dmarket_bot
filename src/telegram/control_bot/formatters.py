"""
formatters.py — Pure functions that format bot data into Markdown text.

These are shared between `cmd_*` and `cb_*` handlers to avoid duplication
(e.g., balance text is shown by both /balance and btn:balance).

v13.2: Added funds hold display, portfolio formatting, daily summary.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from src.config import Config
from src.core.target_sniping.resale_constants import LIST_MIN_MARGIN_PCT
from src.utils.clock_sync import clock_sync
from src.utils.fee_utils import UNKNOWN_FEE_RATE, fees_loaded, get_sell_fee_rate, get_total_fee_rate

if TYPE_CHECKING:
    from src.analytics.self_reflection import ReflectionResult

logger = logging.getLogger("TelegramControl.formatters")


def escape_md(text: str) -> str:
    """Escape user text for the legacy Markdown mode (the bot's default parse mode).

    Only these four characters are escaped there, and only outside of an entity
    (https://core.telegram.org/bots/api/formatting.md); any other backslash is shown as is.
    """
    for ch in ("_", "*", "`", "["):
        text = text.replace(ch, "\\" + ch)
    return text


def code_md(text: str) -> str:
    """User text for a `code` span: nothing can be escaped inside an entity."""
    return "`" + text.replace("`", "'") + "`"


def format_balance(balance: float, equity: dict) -> str:
    """Format the balance text shown in /balance and btn:balance.

    balance is what DMarket reports; equity["cash"] also counts the simulated trades of DRY_RUN.
    """
    simulated = "" if abs(equity["cash"] - balance) < 0.005 else f"\n🏦 On DMarket now: `${balance:.2f}`"
    frozen_str = ""
    if equity.get("frozen", 0) > 0:
        frozen_str = f"\n🔒 *Frozen (TP holds):* `${equity['frozen']:.2f}`"
    return (
        f"💰 *DMarket Balance*\n\n"
        f"💵 Cash: `${equity['cash']:.2f}`{simulated}\n"
        f"💵 Available: `${equity['available']:.2f}`{frozen_str}\n"
        f"📦 Locked in items: `${equity['assets']:.2f}` ({equity['count']} items)\n"
        f"💎 *Total Equity:* `${equity['total']:.2f}`"
    )


def format_status(
    is_running: bool,
    balance_data: dict | None = None,
    crashed: bool = False,
    buy_halt: str | None = None,
    cycle: str | None = None,
    cycle_stale: bool = False,
) -> str:
    """Format the status text shown in /status and btn:refresh_status."""
    state_str = "🟢 RUNNING" if is_running else "🔴 STOPPED"
    if crashed:
        state_str = "💥 CRASHED, press START to run it again (details in the log)"
    elif cycle_stale:
        state_str = "🟠 RUNNING, but the cycles do not work"
    mode = "🧪 SIMULATION" if Config.DRY_RUN else "💸 LIVE TRADING"

    if balance_data is None:
        cash_str = locked_str = total_str = avail_str = frozen_str = "N/A"
    else:
        cash_str = balance_data.get("cash_str", "N/A")
        locked_str = balance_data.get("locked_str", "N/A")
        total_str = balance_data.get("total_str", "N/A")
        avail_str = balance_data.get("avail_str", cash_str)
        frozen_str = balance_data.get("frozen_str", "")

    cs = clock_sync.get_status()

    frozen_line = f"\n   🔒 Frozen: {frozen_str}" if frozen_str else ""
    cycle_line = f"🔄 *Последний успешный проход:* {escape_md(cycle)}\n" if cycle and not cycle_stale else ""
    if cycle and cycle_stale:
        cycle_line = f"🟠 *Торговый цикл* {escape_md(cycle)}\n"
    halt_line = f"⛔ *Покупки остановлены:* {escape_md(buy_halt)}\n" if buy_halt else ""

    return (
        f"📊 *Bot Status*\n\n"
        f"*State:* {escape_md(state_str)}\n"
        f"{cycle_line}"
        f"{halt_line}"
        f"*Mode:* {escape_md(mode)}\n"
        f"*Strategy:* {escape_md(Config.ACTIVE_STRATEGY)}\n"
        f"*Version:* {escape_md(Config.BOT_VERSION)}\n\n"
        f"💰 *Equity:*\n"
        f"   Cash: {escape_md(cash_str)}\n"
        f"   Available: {escape_md(avail_str)}{escape_md(frozen_line)}\n"
        f"   Locked: {escape_md(locked_str)}\n"
        f"   *Total:* {escape_md(total_str)}\n\n"
        f"⚙️ *Risk:*\n"
        f"   Min spread: {Config.INTRA_MIN_SPREAD_PCT}%\n"
        f"   Max position: {Config.MAX_POSITION_RISK_PCT}%\n"
        f"   Default fee: {get_sell_fee_rate()*100:.1f}%\n"
        f"   TP lock: {Config.TRADE_LOCK_HOURS}h\n\n"
        f"💳 *v14.4 Balance-Aware:*\n"
        f"   Reserve: ${Config.BALANCE_RESERVE_USD:.2f}\n"
        f"   Kelly fraction: {Config.KELLY_FRACTION:.0%} Half Kelly\n"
        f"   Dynamic max item: {Config.MAX_SNIPING_PRICE_FLOOR:.0f}—{Config.MAX_SNIPING_PRICE_BALANCE_FRACTION:.0%}×effective balance\n"
        f"   Lock-aware cap: {Config.LOCK_AWARE_LIQUID_FRACTION:.0%} liquid\n"
        f"   Velocity min: {f'{Config.CAPITAL_VELOCITY_MIN}x/wk' if Config.CAPITAL_VELOCITY_ENABLED else 'off'}\n\n"
        f"🕐 *Clock Sync:*\n"
        f"   Offset: {cs['offset_seconds']}s\n"
        f"   Synced: {cs['sync_count']}x | Healthy: {cs['is_healthy']}"
    )


def format_inventory_summary(
    idle: list,
    selling: list,
    sold: list,
    top_n: int = 5,
) -> str:
    """Format inventory text shown in /inventory and btn:inventory."""

    def _row_bool(row, key: str) -> bool:
        try:
            return bool(row[key])
        except (KeyError, IndexError, TypeError):
            return False

    locked = [it for it in idle if it['unlock_at'] > time.time()]
    unlocked = [it for it in idle if it['unlock_at'] <= time.time()]
    exclusive_count = sum(1 for it in idle if _row_bool(it, "exclusive"))

    text = (
        f"📦 *Virtual Inventory*\n\n"
        f"🔒 Locked (trade protection): {len(locked)}\n"
        f"🔓 Unlocked (ready to sell): {len(unlocked)}\n"
        f"⭐ Exclusive (keep forever): {exclusive_count}\n"
        f"🏪 Listed for sale: {len(selling)}\n"
        f"✅ Sold: {len(sold)}\n"
        f"━━━━━━━━━━━━━━\n"
        f"📊 *Total items:* {len(idle) + len(selling) + len(sold)}\n"
    )

    all_items = list(idle) + list(selling)
    if all_items:
        top = sorted(all_items, key=lambda x: -x['buy_price'])[:top_n]
        text += f"\n*Top {min(top_n, len(top))} items by value:*\n"
        for it in top:
            exclusive_mark = " ⭐" if _row_bool(it, "exclusive") else ""
            status_emoji = "🔒" if it['unlock_at'] > time.time() else "🔓"
            strategy = it.get("strategy", "")
            demand_info = ""
            if strategy == "demand":
                q = it.get("demand_ratio", 0) or 0
                obi = it.get("obi_score", 0) or 0
                hold = it.get("hold_days", 0) or 0
                demand_info = f" [Q={q:.1f} OBI={obi:.2f} {hold:.1f}d]"
            text += f"  {status_emoji} {code_md(it['hash_name'][:30])} — ${it['buy_price']:.2f}{exclusive_mark}{demand_info}\n"

    return text


def trades_of_the_bot(sold: Iterable[Any]) -> list[Any]:
    """Sales that count as trades: not the owner's own items (buy price 0) and not reverted sales."""
    return [it for it in sold if (it["buy_price"] or 0) > 0 and not dict(it).get("rollback_refund")]


def _unrealized(idle: list, on_sale: list) -> float:
    """Profit after the sell fee if every item sells: at its list price, or at the lowest price
    the bot would list it for (buy price + LIST_MIN_MARGIN_PCT after the fee)."""
    total = 0.0
    for it in (*idle, *on_sale):
        buy, price = it["buy_price"] or 0, it.get("sell_price") or 0
        if buy <= 0:
            continue
        if price > 0:
            total += price * (1 - get_total_fee_rate(it["hash_name"], price)) - buy
        else:
            total += buy * LIST_MIN_MARGIN_PCT / 100
    return total


def format_profits_summary(
    sold: list,
    idle: list,
    on_sale: list,
    detailed: bool = True,
) -> str:
    """Format P&L text. Used by /profits and btn:profits. `idle` includes locked items."""
    trades = trades_of_the_bot(sold)
    realized = sum(it['profit'] or 0 for it in trades)
    realized_count = len(trades)
    win_count = sum(1 for it in trades if (it['profit'] or 0) > 0)
    win_rate = (win_count / realized_count * 100) if realized_count > 0 else 0

    rollback_count = sum(1 for it in sold if it.get("rollback_refund"))

    unrealized = _unrealized(idle, on_sale)
    held = sum(1 for it in (*idle, *on_sale) if (it["buy_price"] or 0) > 0)

    note = ""
    if not fees_loaded() and any(it.get("sell_price") for it in on_sale):
        note = f"\n_Комиссии ещё не загружены (загрузит START), для выставленных взято {UNKNOWN_FEE_RATE:.0%}_"

    total = realized + unrealized
    total_fees = sum(it['fee_paid'] or 0 for it in trades)

    rollback_line = f"\n   Rollbacks (refunded): {rollback_count}" if rollback_count > 0 else ""

    if detailed:
        return (
            f"📈 *Profit & Loss*\n\n"
            f"💵 *Realized:*\n"
            f"   Total: `${realized:+.2f}`\n"
            f"   Trades: {realized_count} (win rate: {win_rate:.1f}%)\n"
            f"   Fees paid: `${total_fees:.2f}`{rollback_line}\n\n"
            f"📊 *Unrealized (if sold at the list price):*\n"
            f"   Items held: {held}\n"
            f"   Estimated value: `${unrealized:+.2f}`{note}\n\n"
            f"💎 *Total P&L:* `${total:+.2f}`\n"
        )
    else:
        return (
            f"📈 *P&L Summary*\n\n"
            f"💵 Realized: `${realized:+.2f}` ({realized_count} trades, {win_rate:.0f}% win){rollback_line}\n"
            f"📊 Unrealized: `${unrealized:+.2f}` ({held} items){note}\n"
            f"💎 *Total:* `${total:+.2f}`"
        )


def format_portfolio_summary(equity: dict, sold: list) -> str:
    """Format portfolio summary text shown in /portfolio and btn:portfolio."""
    cash = equity["cash"]
    available = equity["available"]
    assets = equity["assets"]
    frozen = equity.get("frozen", 0)
    total = equity["total"]
    count = equity["count"]
    realized = sum(it["profit"] or 0 for it in sold)
    return (
        f"💼 *Portfolio Summary*\n\n"
        f"💵 Cash: `${cash:.2f}`\n"
        f"💵 Available: `${available:.2f}`\n"
        f"🔒 Frozen (TP holds): `${frozen:.2f}`\n"
        f"📦 Assets: `${assets:.2f}` ({count} items)\n"
        f"━━━━━━━━━━━━━━\n"
        f"📈 Realized P&L: `${realized:+.2f}`\n"
        f"💎 *Total Equity:* `${total:.2f}`\n"
    )


def format_daily_summary(
    today_pnl: float,
    today_trades: int,
    today_wins: int,
    total_equity: float | None,
    inventory_value: float,
    frozen: float = 0.0,
) -> str:
    """Format daily briefing shown in /daily and btn:daily."""
    win_rate = (today_wins / today_trades * 100) if today_trades > 0 else 0
    frozen_line = f"\n🔒 Frozen funds: `${frozen:.2f}`" if frozen > 0 else ""
    total = "N/A" if total_equity is None else f"${total_equity:.2f}"
    return (
        f"📅 *Daily Briefing*\n\n"
        f"📈 Today's P&L: `${today_pnl:+.2f}`\n"
        f"🔄 Trades today: {today_trades} (win: {today_wins}, {win_rate:.0f}%)\n"
        f"━━━━━━━━━━━━━━\n"
        f"💰 Total Equity: `{total}`\n"
        f"📦 Inventory Value: `${inventory_value:.2f}`{frozen_line}\n"
    )


def format_analysis(report: ReflectionResult | None) -> str:
    """Format the strategy analysis shown in /analyze and btn:analyze."""
    if report is None or report.confidence <= 0 or report.total_trades_analyzed == 0:
        return (
            "🧠 *Strategy Analysis* — Not enough trade data yet.\n"
            f"Minimum {Config.MIN_TRADES_FOR_ADJUSTMENT} trades required."
        )
    return (
        f"🧠 *Strategy Analysis*\n\n"
        f"Sharpe: {report.sharpe_ratio:.2f}\n"
        f"Sortino: {report.sortino_ratio:.2f}\n"
        f"Max Drawdown: {report.max_drawdown:.1%} (sum of trade returns)\n"
        f"Win Rate: {report.win_rate:.1%}\n"
        f"Total Trades: {report.total_trades_analyzed}\n"
        f"Avg Profit/Trade: ${report.avg_profit_per_trade:+.2f}\n"
        f"Confidence: {report.confidence:.0%}\n\n"
        f"Suggested spread change: {report.recommended_spread_adjustment:+.2f}%"
    )
