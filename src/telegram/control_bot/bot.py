"""
bot.py — Main entry point: create bot/dispatcher, wire routers, run main().

- create_bot(): instantiates Bot + Dispatcher with FSM storage
- _lazy_bot(): singleton wrapper, raises if no token
- main(): wires everything together, starts polling
"""

import logging
import time

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from .callback_data import MenuCallback
from .callbacks import router as cb_router
from .commands import router as cmds_router
from .filters import router as filter_router
from .keyboards import BTN_PANIC, BTN_STOP
from .lifecycle import (
    on_shutdown,
    on_startup,
    set_commands,
)
from .state import _TOKEN, is_admin

logger = logging.getLogger("TelegramControl.bot")

# Master router — combines all sub-routers (filter → commands → callbacks)
# Filters run first (reject non-admins), then commands, then callbacks.
master_router = filter_router
master_router.include_router(cmds_router)
master_router.include_router(cb_router)

# Alias for tests/scripts that import `router` (back-compat with old control_bot.py)
router = master_router


# ============================================================
# Rate limiting middleware
# ============================================================

class ThrottlingMiddleware:
    """Limits how fast a user can send commands/callbacks.

    Prevents rapid-fire abuse even from admin — protects DMarket API
    from accidental hammering (e.g. /balance × 100 creates 100 API
    calls instantly).

    arXiv Large-Scale Study (CMU 2026): financial bots without command
    throttling are in the highest-risk group for accidental DoS.
    Reddit 2025: 1600+ leaked AI agents had no rate limiting.

    Stopping always passes: PANIC pressed right after another button must not be lost.
    """

    ALWAYS = frozenset(
        {BTN_STOP, BTN_PANIC, "/stop_bot", "/panic", MenuCallback(action="stop").pack()}
    )

    def __init__(self, rate_limit: float = 0.5) -> None:
        self.rate_limit = rate_limit
        self._user_last: dict[int, float] = {}

    async def __call__(
        self,
        handler,
        event,
        data: dict,
    ) -> object:
        from aiogram.types import CallbackQuery, Message

        if isinstance(event, (Message, CallbackQuery)):
            user_id = event.from_user.id if event.from_user else None
            asked = event.data if isinstance(event, CallbackQuery) else event.text
            if user_id is not None and asked not in self.ALWAYS:
                now = time.monotonic()
                last = self._user_last.get(user_id)
                if last is not None and now - last < self.rate_limit:
                    logger.debug(
                        f"Throttled user_id={user_id} "
                        f"({(now - last):.2f}s < {self.rate_limit}s)"
                    )
                    if isinstance(event, CallbackQuery):
                        await event.answer("⏳ Too fast, press again")  # or the button keeps spinning
                    return
                self._user_last[user_id] = now
        return await handler(event, data)


class AdminOnlyMiddleware:
    """Blocks all non-admin messages and callbacks before they reach handlers.

    This MUST run before the ThrottlingMiddleware so unauthorized
    users cannot cause rate-limiting side-effects.
    """

    async def __call__(
        self,
        handler,
        event,
        data: dict,
    ) -> object:
        from aiogram.types import CallbackQuery, Message

        if isinstance(event, (Message, CallbackQuery)):
            user_id = event.from_user.id if event.from_user else None
            if user_id is None or not is_admin(user_id):
                if isinstance(event, CallbackQuery):
                    await event.answer("⛔ Access denied", show_alert=True)
                return  # Block the event silently
        return await handler(event, data)


# ============================================================
# Lazy bot/dispatcher singleton
# ============================================================
_bot: Bot | None = None
_dp: Dispatcher | None = None


def create_bot() -> tuple[Bot, Dispatcher]:
    """Create and configure aiogram instances with FSM storage."""
    assert _TOKEN, "TELEGRAM_BOT_TOKEN not set"
    bot = Bot(
        token=_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN),
    )
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)
    dp.message.middleware(AdminOnlyMiddleware())
    dp.callback_query.middleware(AdminOnlyMiddleware())
    dp.message.middleware(ThrottlingMiddleware())
    dp.callback_query.middleware(ThrottlingMiddleware())
    return bot, dp


def _lazy_bot() -> tuple[Bot, Dispatcher]:
    """Singleton wrapper around create_bot(). Raises if no token."""
    global _bot, _dp
    if _bot is None:
        if not _TOKEN:
            raise RuntimeError("TELEGRAM_BOT_TOKEN not set — cannot create bot")
        _bot, _dp = create_bot()
    assert _dp is not None
    return _bot, _dp


# ============================================================
# Main entry point
# ============================================================
async def main() -> None:
    """Main entry point: wire routers, start polling (aiogram stops it on SIGINT/SIGTERM)."""
    logger.info("Telegram Control Bot starting...")
    if not _TOKEN:
        logger.error("Aborting: no TELEGRAM_BOT_TOKEN")
        return

    bot, dp = _lazy_bot()
    dp.include_router(master_router)

    # Telegram keeps unread updates for 24 h: an old START, SELL or LIQUIDATE press must not run now.
    # The call also removes a webhook, with which getUpdates does not work.
    await bot.delete_webhook(drop_pending_updates=True)
    await set_commands(bot)
    await on_startup(bot)
    logger.info("Starting polling...")
    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            close_bot_session=False,  # on_shutdown still says goodbye and closes it
        )
    except Exception:
        logger.exception("Polling crashed")
        raise  # a non-zero exit code for the launcher
    finally:
        await on_shutdown(bot)
