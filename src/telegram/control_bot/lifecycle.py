"""
lifecycle.py — Bot startup and shutdown.

- set_commands(bot): register /commands in Telegram menu
- on_startup(bot): log info, notify admin that bot is online
- on_shutdown(bot): graceful cleanup, notify admin, close session, remove PID file

SIGINT/SIGTERM: aiogram's start_polling stops on them, then bot.main() runs on_shutdown once.
"""

import contextlib
import logging
import os
import time

from aiogram import Bot, types

from src.config import Config

from .formatters import escape_md
from .state import _ADMIN_IDS, state, trading_was_on

logger = logging.getLogger("TelegramControl.lifecycle")


# ============================================================
# Commands registration
# ============================================================
async def set_commands(bot: Bot) -> None:
    """Register all commands in the Telegram bot menu."""
    commands = [
        types.BotCommand(command="start", description="🚀 Open Control Panel"),
        types.BotCommand(command="start_bot", description="▶️ Start sniping loop"),
        types.BotCommand(command="stop_bot", description="⏸ Stop sniping loop"),
        types.BotCommand(command="panic", description="🔥 Emergency stop + cancel offers"),
        types.BotCommand(command="balance", description="💰 Real DMarket balance"),
        types.BotCommand(command="status", description="📊 Bot status + equity"),
        types.BotCommand(command="inventory", description="📦 View inventory"),
        types.BotCommand(command="profits", description="📈 P&L summary"),
        types.BotCommand(command="portfolio", description="💼 Portfolio overview"),
        types.BotCommand(command="daily", description="📅 Daily briefing"),
        types.BotCommand(command="analyze", description="🧠 Strategy analysis"),
        types.BotCommand(command="sell", description="🔍 Sell top-5 idle items (asks first)"),
        types.BotCommand(command="sell_item", description="🎯 Sell one item (incl. ⭐)"),
        types.BotCommand(command="liquidate", description="💧 Sell ALL unlocked items (asks first)"),
        types.BotCommand(command="prices", description="📊 Held items (buy price)"),
        types.BotCommand(command="chart", description="📈 Equity chart"),
        types.BotCommand(command="pnl", description="📊 Daily P&L chart"),
        types.BotCommand(command="test", description="🧪 Test arbitrage for an item"),
        types.BotCommand(command="settings", description="⚙️ View config"),
        types.BotCommand(command="clock", description="🕐 Clock sync status"),
        types.BotCommand(command="errors", description="🧾 Last errors"),
        types.BotCommand(command="notify", description="🔔 Notifications: reports, quiet hours"),
        types.BotCommand(command="refresh", description="🔄 Refresh clocksync"),
        types.BotCommand(command="cancel", description="✖️ Leave the /test dialog"),
        types.BotCommand(command="help", description="🆘 Show all commands"),
    ]
    await bot.set_my_commands(commands)
    logger.info(f"Registered {len(commands)} commands for admins={_ADMIN_IDS}")


# ============================================================
# Startup
# ============================================================
async def on_startup(bot: Bot) -> None:
    """Called on bot startup: log info + notify admin."""
    me = await bot.get_me()
    logger.info(f"Bot started: @{me.username} (id={me.id})")
    logger.info(f"Admin IDs: {_ADMIN_IDS}")
    logger.info(f"Mode: {'DRY_RUN' if Config.DRY_RUN else 'LIVE TRADING'}")
    trading = (
        "⚠️ *Торговля стоит.* До перезапуска она была включена. Нажмите START, чтобы продолжить."
        if await trading_was_on()
        else "Торговля выключена. START включает её."
    )
    for admin_id in _ADMIN_IDS:
        try:
            await bot.send_message(
                str(admin_id),
                f"🤖 *Bot Online!*\n\n"
                f"Version: {escape_md(Config.BOT_VERSION)}\n"
                f"Mode: {'🧪 SIMULATION' if Config.DRY_RUN else '💸 LIVE'}\n"
                f"Time: `{time.strftime('%Y-%m-%d %H:%M:%S')}`\n\n"
                f"{trading}\n\n"
                f"Commands sent while the bot was offline are ignored.\n"
                f"Use /help for commands.",
            )
        except Exception as e:
            logger.error(f"Could not notify admin {admin_id}: {e}", exc_info=True)


# ============================================================
# Shutdown
# ============================================================
async def on_shutdown(bot: Bot) -> None:
    """Graceful shutdown: stop the loop, close the bot, notify admin.

    Cleans up the PID file (if the launcher set one) so subsequent runs
    don't refuse to start due to a stale PID file.
    """
    logger.info("Shutdown signal received...")
    try:
        await state.stop()
    except Exception:
        logger.exception("Error stopping sniping loop on shutdown")
    for admin_id in _ADMIN_IDS:
        with contextlib.suppress(Exception):
            await bot.send_message(
                str(admin_id),
                "🛑 *Bot shutting down.*\n"
                f"Time: `{time.strftime('%Y-%m-%d %H:%M:%S')}`",
            )
    with contextlib.suppress(Exception):
        await bot.session.close()
    # Clean up PID file if launcher set one
    pid_file = os.getenv("TELEGRAM_BOT_PID_FILE")
    if pid_file and os.path.exists(pid_file):
        try:
            os.unlink(pid_file)
            logger.info(f"Removed PID file: {pid_file}")
        except OSError as e:
            logger.warning(f"Could not remove PID file {pid_file}: {e}", exc_info=True)
    logger.info("Shutdown complete.")
