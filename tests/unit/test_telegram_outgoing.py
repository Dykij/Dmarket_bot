"""Messages of the panel arrive even when Telegram refuses their markup or length; a 409 is reported once.

The requests go through the middlewares create_bot() installs, on top of the checking API double.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramConflictError, TelegramNetworkError
from aiogram.methods import EditMessageText, GetUpdates, SendMessage
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from aiogram.utils.backoff import Backoff

from src.analytics.self_reflection import self_reflection
from src.telegram.control_bot import bot as bot_mod
from src.telegram.control_bot import callbacks
from src.telegram.control_bot.callback_data import ConfirmCallback
from src.telegram.control_bot.resilience import edit_text, show_result
from src.telegram.notifier import notifier
from src.utils import clock
from tests.unit.telegram_harness import Chatting, message, utf16_units
from tests.unit.test_telegram_handlers import chat  # noqa: F401  (fixture)

CUT = "… обрезано"
KEYBOARD = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="OK", callback_data="noop")]])
BROKEN = "*Итог* по\\_счёту: AK_47"  # the last `_` opens an entity that never ends
BROKEN_PLAIN = "*Итог* по_счёту: AK_47"


@pytest.fixture
def panel(chat: Chatting) -> Chatting:  # noqa: F811
    for middleware in bot_mod.create_bot()[0].session.middleware:
        chat.api.middleware(middleware)
    return chat


def _shown_message(panel: Chatting) -> Message:
    return message("old", 1).as_(panel.bot)


def _refuse_all(panel: Chatting, monkeypatch, description: str) -> list[str]:
    refused: list[str] = []

    async def make_request(_bot, method, timeout=None):
        refused.append(type(method).__name__)
        raise TelegramBadRequest(method, f"Bad Request: {description}")

    monkeypatch.setattr(panel.api, "make_request", make_request)
    return refused


# ---- markup Telegram can not parse ----

@pytest.mark.parametrize("send", [
    lambda m: m.answer(BROKEN, reply_markup=KEYBOARD),
    lambda m: edit_text(m, BROKEN, KEYBOARD),
    lambda m: m.answer_photo(BufferedInputFile(b"png", "a.png"), caption=BROKEN, reply_markup=KEYBOARD),
], ids=["answer", "edit_text", "photo"])
async def test_refused_markup_is_sent_once_more_as_plain_text_with_its_buttons(panel, send) -> None:
    await send(_shown_message(panel))
    assert panel.api.shown == [BROKEN_PLAIN]
    first, second = panel.api.calls
    assert type(first) is type(second)
    assert second.reply_markup == KEYBOARD
    assert second.parse_mode is None


async def test_result_with_refused_markup_replaces_the_message(panel) -> None:
    await show_result(_shown_message(panel), BROKEN)
    assert panel.api.shown == [BROKEN_PLAIN]
    assert [type(c) for c in panel.api.calls] == [EditMessageText, EditMessageText]


async def test_sale_with_refused_markup_is_reported_as_done_and_runs_once(panel, monkeypatch) -> None:
    sale = AsyncMock(return_value=BROKEN)
    monkeypatch.setattr(callbacks, "sell_top", sale)
    shown = await panel.press(ConfirmCallback(action="yes", context="sell_top").pack())
    assert shown[-1] == BROKEN_PLAIN
    sale.assert_awaited_once()


async def test_second_refusal_is_raised(panel, monkeypatch) -> None:
    refused = _refuse_all(panel, monkeypatch, "can't parse entities: Can't find end of the entity")
    with pytest.raises(TelegramBadRequest, match="can't parse entities"):
        await _shown_message(panel).answer(BROKEN)
    assert refused == ["SendMessage", "SendMessage"]


async def test_other_bad_request_is_raised_and_not_repeated(panel, monkeypatch) -> None:
    refused = _refuse_all(panel, monkeypatch, "chat not found")
    with pytest.raises(TelegramBadRequest, match="chat not found"):
        await _shown_message(panel).answer("text")
    assert refused == ["SendMessage"]


@pytest.mark.parametrize("parse_mode", [None, "HTML"])
async def test_only_legacy_markdown_is_repeated(panel, monkeypatch, parse_mode: str | None) -> None:
    refused = _refuse_all(panel, monkeypatch, "can't parse entities: whatever")
    with pytest.raises(TelegramBadRequest):
        await _shown_message(panel).answer("text", parse_mode=parse_mode)
    assert refused == ["SendMessage"]


@pytest.mark.parametrize("text", ["*fine*", BROKEN], ids=["fine", "broken"])
async def test_edit_that_changes_nothing_is_still_ignored(panel, text: str) -> None:
    for _ in range(2):
        await edit_text(_shown_message(panel), text)
    assert len(panel.api.shown) == 1


async def test_text_of_a_refused_message_is_not_logged(panel, caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        await _shown_message(panel).answer(BROKEN)
        await _shown_message(panel).answer("secret " * 1000)
    assert "SendMessage" in caplog.text
    assert "AK_47" not in caplog.text and "secret" not in caplog.text


# ---- length ----

@pytest.mark.parametrize(("text", "parse_mode"), [
    ("a" * 4096, "Markdown"),
    ("😀" * 2048, "Markdown"),
    ("\\_" * 4096, "Markdown"),              # Telegram counts what is left after parsing
    ("*b* `c` " + "a" * 4092, "Markdown"),
    ("\\_" * 2048, None),
], ids=["letters", "emoji", "escaped", "marked", "plain"])
async def test_text_that_fits_is_sent_as_it_is(panel, text: str, parse_mode: str | None) -> None:
    await _shown_message(panel).answer(text, parse_mode=parse_mode)
    assert [c.text for c in panel.api.calls] == [text]
    assert utf16_units(panel.api.shown[0]) == 4096


@pytest.mark.parametrize(("text", "parse_mode"), [
    ("a" * 4097, "Markdown"),
    ("a" * 4095 + "😀", "Markdown"),
    ("a" * (4096 - len(CUT) - 1) + "😀" * 50, "Markdown"),  # the cut falls inside the first emoji
    ("\\_" * 4097, "Markdown"),
    ("\\_" * 2049, None),
], ids=["letters", "emoji", "emoji-on-the-cut", "escaped", "plain"])
async def test_longer_text_is_cut_with_a_mark(panel, text: str, parse_mode: str | None) -> None:
    await _shown_message(panel).answer(text, reply_markup=KEYBOARD, parse_mode=parse_mode)
    (shown,) = panel.api.shown
    whole = text.replace("\\_", "_") if parse_mode else text
    assert shown.endswith(CUT)
    assert whole.startswith(shown.removesuffix(CUT))
    assert 4095 <= utf16_units(shown) <= 4096
    assert panel.api.calls[-1].reply_markup == KEYBOARD


@pytest.mark.parametrize(("length", "cut"), [(1024, False), (1025, True)])
async def test_photo_caption_has_its_own_limit(panel, length: int, cut: bool) -> None:
    await _shown_message(panel).answer_photo(BufferedInputFile(b"png", "a.png"), caption="a" * length)
    (shown,) = panel.api.shown
    assert (len(shown), shown.endswith(CUT)) == (1024, cut)


@pytest.mark.parametrize("text", [
    "*" + "a" * 5000 + "*",
    "`" + "a" * 5000 + "`",
    "*b* " * 1300 + "_",  # fits only while the markup counts as markup, and it does not
], ids=["bold", "code", "marks-in-plain"])
async def test_cut_that_breaks_the_markup_still_arrives(panel, text: str) -> None:
    await _shown_message(panel).answer(text)
    (shown,) = panel.api.shown
    assert shown.endswith(CUT) and len(shown) == 4096
    assert len(panel.api.calls) == 2


async def test_backslashes_inside_code_count_as_characters(panel) -> None:
    """Nothing is an escape inside an entity: 3000 pairs there are 6000 characters."""
    await _shown_message(panel).answer("`" + "\\_" * 3000 + "`")
    assert panel.api.shown == ["`" + "_" * 3000 + "`"]


async def test_the_request_of_the_caller_is_not_changed(panel) -> None:
    request = SendMessage(chat_id=1, text="*" + "a" * 5000)
    await panel.bot(request)
    assert request.text == "*" + "a" * 5000
    assert request.parse_mode is not None


# ---- /analyze ----

async def test_analyze_says_it_is_working_before_it_starts(panel, monkeypatch) -> None:
    shown_at_start: list[str] = []

    async def analyze() -> None:
        shown_at_start.extend(panel.api.shown)

    monkeypatch.setattr(self_reflection, "analyze_recent_trades", analyze)
    shown = await panel.say("/analyze")
    assert shown_at_start == ["⏳ Считаю…"]
    assert len(shown) == 2 and "Анализ стратегии" in shown[1]
    assert panel.api.calls[-1].reply_markup is not None


async def test_analyze_answers_when_the_first_message_is_lost(panel, monkeypatch) -> None:
    real, lost = panel.api.make_request, []

    async def make_request(bot, method, timeout=None):
        if isinstance(method, SendMessage) and not lost:
            lost.append(method)
            raise TelegramNetworkError(method, "Cannot connect")
        return await real(bot, method, timeout)

    monkeypatch.setattr(panel.api, "make_request", make_request)
    (shown,) = await panel.say("/analyze")
    assert "Анализ стратегии" in shown


# ---- 409: another copy of the panel polls with the same token ----

class Polling:
    """getUpdates calls at chosen moments; collects what the notifier was asked to send."""

    def __init__(self, panel: Chatting, monkeypatch) -> None:
        self.panel, self.now, self.sent = panel, 0.0, []
        self.answer: Callable[[GetUpdates], list[Update]] = lambda _method: []
        real = panel.api.make_request

        async def make_request(bot, method, timeout=None):
            return self.answer(method) if isinstance(method, GetUpdates) else await real(bot, method, timeout)

        async def custom(text: str, severity: str = "info") -> bool:
            self.sent.append(text)
            return True

        monkeypatch.setattr(panel.api, "make_request", make_request)
        monkeypatch.setattr(clock, "monotonic_ts", lambda: self.now)
        monkeypatch.setattr(notifier, "custom", custom)

    @staticmethod
    def conflict(method: GetUpdates) -> list[Update]:
        raise TelegramConflictError(method, "Conflict: terminated by other getUpdates request")

    async def refused_at(self, *moments: float) -> None:
        self.answer = self.conflict
        for self.now in moments:
            with pytest.raises(TelegramConflictError):
                await self.panel.bot(GetUpdates(timeout=10))
            await asyncio.sleep(0)

    async def answered_at(self, *moments: float) -> None:
        self.answer = lambda _method: []
        for self.now in moments:
            assert await self.panel.bot(GetUpdates(timeout=10)) == []
            await asyncio.sleep(0)


@pytest.fixture
def polling(panel: Chatting, monkeypatch) -> Polling:
    return Polling(panel, monkeypatch)


async def test_short_conflict_after_a_restart_is_not_reported(polling: Polling) -> None:
    await polling.refused_at(0, 5, 59.9)
    await polling.answered_at(65, 200)
    assert polling.sent == []


async def test_lasting_conflict_is_reported_once(polling: Polling, caplog) -> None:
    await polling.refused_at(0, 30, 60, 90, 120, 150, 180)
    (warning,) = polling.sent
    assert "вторая копия панели" in warning and "остановите лишнюю" in warning
    assert [r.name for r in caplog.records if "409" in r.getMessage()] == ["TelegramControl.outgoing"]


async def test_command_received_between_two_conflicts_does_not_hide_them(polling: Polling) -> None:
    """The server stops only an empty wait: a pressed button is delivered to one of the copies."""
    await polling.refused_at(0, 25)
    await polling.answered_at(30)
    await polling.refused_at(35, 60)
    assert len(polling.sent) == 1
    await polling.answered_at(65)
    await polling.refused_at(70, 130)
    assert len(polling.sent) == 1


async def test_end_of_the_conflict_is_reported_once_and_a_new_one_again(polling: Polling) -> None:
    await polling.refused_at(0, 30, 60)
    await polling.answered_at(61, 119.9)
    assert len(polling.sent) == 1
    await polling.answered_at(120, 130, 500)
    assert len(polling.sent) == 2
    assert "прошёл" in polling.sent[1]
    await polling.refused_at(1000, 1030)
    assert len(polling.sent) == 2
    await polling.refused_at(1060)
    assert len(polling.sent) == 3


async def test_separate_short_conflicts_do_not_add_up(polling: Polling) -> None:
    for start in (0, 100, 200):
        await polling.refused_at(start, start + 5)
        await polling.answered_at(start + 10)
    assert polling.sent == []


@pytest.mark.parametrize("hangs", [False, True])
async def test_broken_notifier_does_not_stop_the_polling(polling: Polling, monkeypatch, caplog, hangs: bool) -> None:
    called = []

    async def custom(_text: str, severity: str = "info") -> bool:
        called.append(severity)
        if hangs:
            await asyncio.Event().wait()
        raise RuntimeError("https://api.telegram.org/bot1:t/sendMessage")

    monkeypatch.setattr(notifier, "custom", custom)
    async with asyncio.timeout(5):
        await polling.refused_at(0, 30, 60, 70)
        await polling.answered_at(200)
    assert len(called) == 2
    assert "bot1:t" not in caplog.text


async def test_cancelled_polling_stays_cancelled(polling: Polling) -> None:
    def cancelled(_method: GetUpdates) -> list[Update]:
        raise asyncio.CancelledError

    await polling.refused_at(0, 30, 60)
    polling.answer = cancelled
    with pytest.raises(asyncio.CancelledError):
        await polling.panel.bot(GetUpdates(timeout=10))
    assert len(polling.sent) == 1


async def test_aiogram_goes_on_polling_through_the_conflict(polling: Polling, monkeypatch) -> None:
    update = Update(update_id=7, message=message("/panic", 1))

    async def asleep(_self: Backoff) -> None:
        polling.now += 5
        await asyncio.sleep(0)

    def answer(method: GetUpdates) -> list[Update]:
        return [update] if polling.now >= 100 else polling.conflict(method)

    monkeypatch.setattr(Backoff, "asleep", asleep)
    polling.answer = answer
    updates = polling.panel.dp._listen_updates(polling.panel.bot, polling_timeout=10)
    async with asyncio.timeout(5):
        assert await anext(updates) is update
    await updates.aclose()
    assert len(polling.sent) == 1


async def test_conflict_of_another_request_is_not_the_polling_conflict(polling: Polling, monkeypatch) -> None:
    async def make_request(_bot, method, timeout=None):
        raise TelegramConflictError(method, "Conflict")

    monkeypatch.setattr(polling.panel.api, "make_request", make_request)
    for polling.now in (0, 30, 60):
        with pytest.raises(TelegramConflictError):
            await _shown_message(polling.panel).answer("text")
    await asyncio.sleep(0)
    assert polling.sent == []
