"""
outgoing.py — Layers of the bot session, one place for every request of the panel.

- OutgoingTextMiddleware: a message Telegram refuses for its length or markup arrives cut or plain
- PollingConflictMiddleware: tells the owner about a second copy of the panel (409 on getUpdates)
- visible_length: what counts towards the limit of a message
"""

import asyncio
import logging
import re
from collections.abc import Iterable

from aiogram.client.default import Default
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramConflictError
from aiogram.methods import EditMessageText, GetUpdates, SendMessage, SendPhoto

from src.utils import clock

logger = logging.getLogger("TelegramControl.outgoing")

# https://core.telegram.org/bots/api#sendmessage, #sendphoto: "characters after entities parsing"
MAX_TEXT = 4096
MAX_CAPTION = 1024
CUT_MARK = "… обрезано"

_ESCAPED = re.compile(r"\\([_*`\[])")
_ESCAPED_OR_CHAR = re.compile(r"\\[_*`\[]|.", re.DOTALL)
# An escaped character or a closed entity of legacy Markdown; the group is the part the reader sees
_MARKUP = re.compile(
    r"\\([_*`\[])|```(.*?)```|`([^`]*)`|\*([^*]*)\*|_([^_]*)_|\[([^\]]*)\](?:\([^)]*\))?", re.DOTALL
)


def _utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def visible_length(markdown: str) -> int:
    """Length after legacy Markdown parsing; a character outside the BMP (an emoji) counts as two."""
    return _utf16_units(_MARKUP.sub(lambda m: m[m.lastindex or 0], markdown))


def _cut(characters: Iterable[str], limit: int) -> str:
    """The first characters that fit together with CUT_MARK; an escaped one comes as a pair and counts as one."""
    room = limit - _utf16_units(CUT_MARK)
    kept = []
    for character in characters:
        room -= _utf16_units(character[-1])
        if room < 0:
            break
        kept.append(character)
    logger.warning("A message is over the limit of %d characters and is cut", limit)
    return "".join(kept) + CUT_MARK


def _fit_markdown(text: str, limit: int) -> str:
    if visible_length(text) <= limit:
        return text
    cut = _cut(_ESCAPED_OR_CHAR.findall(text), limit)
    # Inside an entity a backslash is a character of its own: there a pair counts as two
    return cut if visible_length(cut) <= limit else _cut(text, limit)


def _fit_plain(text: str, limit: int) -> str:
    return text if _utf16_units(text) <= limit else _cut(text, limit)


class OutgoingTextMiddleware(BaseRequestMiddleware):
    """Cuts a text over the limit; sends it once more without markup when Telegram can not parse it.

    Telegram answers "can't parse entities" instead of sending, so the second request is not a second
    message. It repeats the request only, never the handler that made it. Every other error, and an
    error of the second request, goes to the caller.
    """

    async def __call__(self, make_request, bot, method):
        if not isinstance(method, (SendMessage, EditMessageText, SendPhoto)):
            return await make_request(bot, method)
        field, limit = ("caption", MAX_CAPTION) if isinstance(method, SendPhoto) else ("text", MAX_TEXT)
        text = getattr(method, field)
        if not text:
            return await make_request(bot, method)
        mode = bot.default[method.parse_mode.name] if isinstance(method.parse_mode, Default) else method.parse_mode
        if not mode:
            return await make_request(bot, method.model_copy(update={field: _fit_plain(text, limit)}))
        if mode != ParseMode.MARKDOWN:  # the panel sends no other markup, its length is not known here
            return await make_request(bot, method)
        try:
            return await make_request(bot, method.model_copy(update={field: _fit_markdown(text, limit)}))
        except TelegramBadRequest as e:
            if "can't parse entities" not in e.message:
                raise
            logger.warning("Markup of %s is refused, sending plain text: %s", type(method).__name__, e.message[:200])
        plain = _fit_plain(_ESCAPED.sub(r"\1", text), limit)
        return await make_request(bot, method.model_copy(update={field: plain, "parse_mode": None}))


CONFLICT_WARNING = (
    "⚠️ С этим же токеном работает вторая копия панели, команды могут теряться. "
    "Найдите и остановите лишнюю."
)
CONFLICT_OVER = "✅ Конфликт прошёл: вторая копия панели больше не мешает."


async def _notify_owner(text: str) -> None:
    """A failure is logged: the polling does not depend on it."""
    try:
        from src.telegram.notifier import notifier

        await notifier.custom(text, severity="warning")
    except Exception as e:  # the text of the error may hold the URL with the token
        logger.warning("The owner is not told about the 409: %s", type(e).__name__)


class PollingConflictMiddleware(BaseRequestMiddleware):
    """One warning when 409 on getUpdates lasts HOLD_SECONDS, one message when it is over.

    aiogram repeats getUpdates after a 409 for ever and only logs it; the error still goes there. A
    single answer does not end the conflict: the server stops only an empty wait of the other copy, so
    a pressed button is delivered to one of them. It is over after HOLD_SECONDS without a 409.
    """

    HOLD_SECONDS = 60.0

    def __init__(self) -> None:
        self._first_at: float | None = None
        self._last_at = 0.0
        self._warned = False
        self._alerts: set[asyncio.Task[None]] = set()

    async def __call__(self, make_request, bot, method):
        if not isinstance(method, GetUpdates):
            return await make_request(bot, method)
        try:
            updates = await make_request(bot, method)
        except TelegramConflictError as e:
            self._on_conflict(e.message)
            raise
        self._on_answer()
        return updates

    def _on_conflict(self, description: str) -> None:
        now = clock.monotonic_ts()
        if self._first_at is None or now - self._last_at >= self.HOLD_SECONDS:
            self._first_at = now
        self._last_at = now
        if not self._warned and now - self._first_at >= self.HOLD_SECONDS:
            self._warned = True
            logger.warning("getUpdates is refused with 409 for %.0f s: %s", now - self._first_at, description)
            self._tell(CONFLICT_WARNING)

    def _on_answer(self) -> None:
        if self._warned and clock.monotonic_ts() - self._last_at >= self.HOLD_SECONDS:
            self._warned = False
            logger.info("getUpdates works again, no 409 for %.0f s", self.HOLD_SECONDS)
            self._tell(CONFLICT_OVER)

    def _tell(self, text: str) -> None:
        """In the background: a slow notifier must not hold up the polling."""
        alert = asyncio.create_task(_notify_owner(text))
        self._alerts.add(alert)
        alert.add_done_callback(self._alerts.discard)
