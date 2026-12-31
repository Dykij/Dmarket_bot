"""Feeds updates to the real aiogram dispatcher; the Bot API is replaced by a checking double.

The double refuses what Telegram refuses (https://core.telegram.org/bots/api/formatting.md):
an unclosed legacy Markdown entity, a text over 4096 or a caption over 1024 characters after
parsing (counted in UTF-16 units, the strictest reading), an edit that changes nothing.
"""

from __future__ import annotations

import re
import time
from collections.abc import AsyncGenerator
from itertools import count
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.default import Default
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, SendPhoto
from aiogram.types import CallbackQuery, Chat, Message, Update, User

ADMIN = 777
_ids = count(1000)


def rendered(text: str) -> str:
    """What the user reads after legacy Markdown parsing; ValueError if Telegram cannot parse it."""
    out, i = "", 0
    while i < len(text):
        c = text[i]
        if c == "\\" and text[i + 1 : i + 2] in tuple("_*`["):
            out += text[i + 1]
            i += 2
        elif c in "_*`":
            mark = "```" if text.startswith("```", i) else c
            end = text.find(mark, i + len(mark))
            if end < 0:
                raise ValueError(f"can't find end of the entity: {text[i : i + 30]!r}")
            out += text[i + len(mark) : end]
            i = end + len(mark)
        elif c == "[":
            end = text.find("]", i)
            if end < 0:
                raise ValueError(f"can't find end of the entity: {text[i : i + 30]!r}")
            out += text[i + 1 : end]
            i = end + 1
        else:
            out += c
            i += 1
    return out


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


class ApiDouble(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[Any] = []
        self.shown: list[str] = []  # texts as the user reads them, in order
        self._text_of: dict[int, tuple[str, Any]] = {}

    async def close(self) -> None: ...

    async def stream_content(self, *_: Any, **__: Any) -> AsyncGenerator[bytes, None]:
        yield b""

    async def make_request(self, bot: Bot, method: Any, timeout: Any = None) -> Any:
        self.calls.append(method)
        if isinstance(method, (SendMessage, EditMessageText)):
            text = self._read(bot, method, method.text)
            if not 1 <= utf16_units(text) <= 4096:
                raise TelegramBadRequest(method, "Bad Request: message is too long")
            now = (text, method.reply_markup)
            if isinstance(method, EditMessageText):
                if self._text_of.get(method.message_id) == now:
                    raise TelegramBadRequest(method, "Bad Request: message is not modified")
                message_id = method.message_id
            else:
                message_id = next(_ids)
            self._text_of[message_id] = now
            self.shown.append(text)
            return message(text, message_id).as_(bot)
        if isinstance(method, SendPhoto):
            caption = self._read(bot, method, method.caption or "")
            if utf16_units(caption) > 1024:
                raise TelegramBadRequest(method, "Bad Request: message caption is too long")
            self.shown.append(caption)
            return message("", next(_ids)).as_(bot)
        return True

    @staticmethod
    def _read(bot: Bot, method: Any, text: str) -> str:
        mode = method.parse_mode
        if isinstance(mode, Default):
            mode = bot.default.parse_mode
        try:
            return rendered(text) if mode else text
        except ValueError as e:
            raise TelegramBadRequest(method, f"Bad Request: can't parse entities: {e}") from e

    @property
    def answered(self) -> int:
        return sum(isinstance(c, AnswerCallbackQuery) for c in self.calls)


def message(text: str, message_id: int, user_id: int = ADMIN) -> Message:
    return Message(
        message_id=message_id,
        date=int(time.time()),
        chat=Chat(id=ADMIN, type="private"),
        from_user=User(id=user_id, is_bot=False, first_name="A"),
        text=text,
    )


class Chatting:
    """One admin chat with the control bot."""

    def __init__(self, bot: Bot, dp: Dispatcher, api: ApiDouble) -> None:
        self.bot, self.dp, self.api = bot, dp, api

    async def say(self, text: str, user_id: int = ADMIN) -> list[str]:
        start = len(self.api.shown)
        update = Update(update_id=next(_ids), message=message(text, next(_ids), user_id))
        await self.dp.feed_update(self.bot, update)
        return self.api.shown[start:]

    async def press(self, data: str, message_id: int = 1, user_id: int = ADMIN) -> list[str]:
        start = len(self.api.shown)
        query = CallbackQuery(
            id=str(next(_ids)),
            from_user=User(id=user_id, is_bot=False, first_name="A"),
            chat_instance="1",
            data=data,
            message=message("old", message_id),
        )
        await self.dp.feed_update(self.bot, Update(update_id=next(_ids), callback_query=query))
        return self.api.shown[start:]


def commands_in(text: str) -> set[str]:
    return set(re.findall(r"/([a-z_]+)", text))
