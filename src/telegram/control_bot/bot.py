"""
bot.py — Main entry point: create bot/dispatcher, wire routers, run main().

- create_bot(): instantiates Bot + Dispatcher with FSM storage
- _lazy_bot(): singleton wrapper, raises if no token
- main(): wires everything together, starts polling
"""

import asyncio
import logging
import time

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import GetUpdates

from src.utils.live_guard import force_dry_run_outside_production

from .callback_data import MenuCallback
from . import error_log
from .callbacks import router as cb_router
from .commands import router as cmds_router
from .external_ping import ping_forever, ping_url
from .filters import router as filter_router
from .keyboards import BTN_PANIC, BTN_STOP
from .lifecycle import (
    on_shutdown,
    on_startup,
    set_commands,
)
from .outgoing import OutgoingTextMiddleware, PollingConflictMiddleware
from .state import _TOKEN, is_admin, state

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
                        await event.answer("⏳ Слишком часто, нажмите ещё раз")  # or the button keeps spinning
                    return
                self._user_last[user_id] = now
        return await handler(event, data)


class RetryAfterMiddleware(BaseRequestMiddleware):
    """Sends a call again when Telegram answered 429 and asked to wait a short time.

    https://core.telegram.org/bots/api#responseparameters (retry_after). Without it the
    answer to a command was lost. Polling is left alone: aiogram has its own backoff for it.
    """

    MAX_WAIT_S = 30.0
    ATTEMPTS = 3

    async def __call__(self, make_request, bot, method):
        for _ in range(self.ATTEMPTS - 1):
            try:
                return await make_request(bot, method)
            except TelegramRetryAfter as e:
                if isinstance(method, GetUpdates) or e.retry_after > self.MAX_WAIT_S:
                    raise
                logger.warning("Telegram 429 on %s, waiting %ss", type(method).__name__, e.retry_after)
                await asyncio.sleep(e.retry_after)
        return await make_request(bot, method)


class AdminOnlyMiddleware:
    """Blocks all non-admin messages and callbacks before they reach handlers.

    Works in the private chat only: in a group everybody would see the balance.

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
            shown_in = event.message if isinstance(event, CallbackQuery) else event
            private = shown_in is None or shown_in.chat.type == ChatType.PRIVATE
            if user_id is None or not is_admin(user_id) or not private:
                if isinstance(event, CallbackQuery):
                    await event.answer("⛔ Доступ закрыт", show_alert=True)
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
    bot.session.middleware(PollingConflictMiddleware())
    bot.session.middleware(OutgoingTextMiddleware())
    bot.session.middleware(RetryAfterMiddleware())  # innermost: each of the two requests above may wait out a 429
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
START_RETRY_S = (2.0, 60.0)  # first and longest pause between attempts to reach Telegram at the start


async def _drop_old_updates(bot: Bot) -> None:
    """Forget updates sent while the bot was off; wait for the network as long as it takes.

    Telegram keeps unread updates for 24 h: an old START, SELL or LIQUIDATE press must not run now.
    The call also removes a webhook, with which getUpdates does not work.
    """
    pause, longest = START_RETRY_S
    while True:
        try:
            await bot.delete_webhook(drop_pending_updates=True)
            return
        except (TelegramNetworkError, TelegramServerError, TelegramRetryAfter) as e:
            wait = max(pause, getattr(e, "retry_after", 0))
            logger.warning("Telegram is not reachable (%s), next attempt in %.0fs", type(e).__name__, wait)
            await asyncio.sleep(wait)
            pause = min(pause * 2, longest)


async def main() -> None:
    """Main entry point: wire routers, start polling (aiogram stops it on SIGINT/SIGTERM)."""
    logger.info("Telegram Control Bot starting...")
    force_dry_run_outside_production()
    if not _TOKEN:
        logger.error("Aborting: no TELEGRAM_BOT_TOKEN")
        return

    error_log.install()  # для /errors: ошибки этого запуска в памяти
    bot, dp = _lazy_bot()
    dp.include_router(master_router)
    url = ping_url()
    pinging = asyncio.create_task(ping_forever(url, state)) if url else None

    try:
        await _drop_old_updates(bot)
        for step in (set_commands, on_startup):
            try:
                await step(bot)
            except Exception as e:  # the menu and the greeting are not worth a stopped bot
                logger.warning("Start step failed, going on: %s", e)
        from src.telegram.notifier import notifier  # восстановленная очередь уходит после старта
        await notifier.start_pending()
        logger.info("Starting polling...")
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            close_bot_session=False,  # on_shutdown still says goodbye and closes it
        )
    except Exception:
        logger.exception("Control bot crashed")
        raise  # a non-zero exit code for the launcher
    finally:
        if pinging is not None:
            pinging.cancel()
        await on_shutdown(bot)
