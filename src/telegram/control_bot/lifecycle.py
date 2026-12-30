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
        types.BotCommand(command="start", description="🚀 Панель управления"),
        types.BotCommand(command="start_bot", description="▶️ Запустить торговлю"),
        types.BotCommand(command="stop_bot", description="⏸ Остановить торговлю"),
        types.BotCommand(command="panic", description="🔥 Аварийная остановка и отмена заявок"),
        types.BotCommand(command="balance", description="💰 Баланс на DMarket"),
        types.BotCommand(command="status", description="📊 Состояние и капитал"),
        types.BotCommand(command="inventory", description="📦 Инвентарь"),
        types.BotCommand(command="profits", description="📈 Прибыль и убыток"),
        types.BotCommand(command="portfolio", description="💼 Портфель"),
        types.BotCommand(command="daily", description="📅 Сводка за день"),
        types.BotCommand(command="analyze", description="🧠 Анализ стратегии"),
        types.BotCommand(command="sell", description="🔍 Продать 5 залежавшихся (спрашивает)"),
        types.BotCommand(command="sell_item", description="🎯 Продать один предмет (вкл. ⭐)"),
        types.BotCommand(command="liquidate", description="💧 Продать ВСЕ свободные (спрашивает)"),
        types.BotCommand(command="prices", description="📊 Купленные предметы и цены"),
        types.BotCommand(command="chart", description="📈 График капитала"),
        types.BotCommand(command="pnl", description="📊 График прибыли за день"),
        types.BotCommand(command="test", description="🧪 Проверить арбитраж предмета"),
        types.BotCommand(command="settings", description="⚙️ Текущие настройки"),
        types.BotCommand(command="clock", description="🕐 Статус синхронизации часов"),
        types.BotCommand(command="refresh", description="🔄 Обновить синхронизацию"),
        types.BotCommand(command="cancel", description="✖️ Выйти из диалога /test"),
        types.BotCommand(command="help", description="🆘 Все команды"),
        types.BotCommand(command="errors", description="🧾 Последние ошибки"),
        types.BotCommand(command="notify", description="🔔 Уведомления: отчёты и тихие часы"),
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
                f"🤖 *Бот запущен!*\n\n"
                f"Версия: {escape_md(Config.BOT_VERSION)}\n"
                f"Режим: {'🧪 симуляция' if Config.DRY_RUN else '💸 боевой'}\n"
                f"Время: `{time.strftime('%Y-%m-%d %H:%M:%S')}`\n\n"
                f"{trading}\n\n"
                f"Команды, присланные пока бот был выключен, игнорируются.\n"
                f"Все команды: /help.",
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
                "🛑 *Бот выключается.*\n"
                f"Время: `{time.strftime('%Y-%m-%d %H:%M:%S')}`",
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
