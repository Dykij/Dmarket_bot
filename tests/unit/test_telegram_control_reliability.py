"""The control bot keeps its promises when Telegram is slow, refuses, or is not reachable at all."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import AnswerCallbackQuery, DeleteWebhook, EditMessageText, SendMessage
from aiogram.types import CallbackQuery, Chat, Update, User

from src.core.live_shadow import live_shadow
from src.core.resale_pipeline import ResalePipeline
from src.core.target_sniping.position_guard import _PositionGuardMixin
from src.telegram.control_bot import bot as bot_mod
from src.telegram.control_bot.callback_data import ConfirmCallback, MenuCallback, SellItemCallback
from src.telegram.control_bot.commands import control, sell_item
from src.telegram.control_bot.keyboards import BTN_PANIC, BTN_STOP
from tests.unit.telegram_harness import ADMIN, Chatting, message
from tests.unit.test_telegram_handlers import chat  # noqa: F401  (fixture)

NO_OFFERS = {
    "confirmed": 0, "failed": 0, "unconfirmed": 0, "unknown": 0,
    "not_sent": 0, "simulated": 0, "failure_codes": "-",
}
LIQUIDATED = {
    "liquidated": 1, "total_value": 5.0, "errors": 0,
    "skipped_no_price": 0, "exclusive": 0, "unknown": [],
}
YES = ConfirmCallback(action="yes", context="liquidate").pack()
SELL_YES = ConfirmCallback(action="yes", context="sell_top").pack()


def _refuse(chat: Chatting, monkeypatch, *kinds: type, error, times: int = 10**6) -> list[str]:  # noqa: F811
    """The API double raises `error(method)` for the first `times` calls of these methods."""
    real, refused = chat.api.make_request, []

    async def make_request(bot, method, timeout=None):
        if isinstance(method, kinds) and len(refused) < times:
            refused.append(type(method).__name__)
            raise error(method)
        return await real(bot, method, timeout)

    monkeypatch.setattr(chat.api, "make_request", make_request)
    return refused


def _no_network(method):
    return TelegramNetworkError(method, "Cannot connect to host api.telegram.org")


def _too_old(method):
    return TelegramBadRequest(method, "Bad Request: query is too old and response timeout expired")


@pytest.fixture
def stop(monkeypatch) -> AsyncMock:
    mock = AsyncMock(return_value=True)
    monkeypatch.setattr(control.state, "stop", mock)
    return mock


# ---- stopping must not depend on Telegram ----

@pytest.mark.parametrize("command", ["/panic", BTN_PANIC])
async def test_panic_stops_and_cancels_when_telegram_is_unreachable(chat, stop, monkeypatch, command) -> None:  # noqa: F811
    cancel = AsyncMock(return_value=(NO_OFFERS, 0, "yes"))
    monkeypatch.setattr(control, "_cancel_all_offers", cancel)
    _refuse(chat, monkeypatch, SendMessage, error=_no_network)
    await chat.say(command)
    stop.assert_awaited_once()
    cancel.assert_awaited_once()


async def test_panic_report_arrives_when_only_the_first_message_was_lost(chat, stop, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(control, "_cancel_all_offers", AsyncMock(return_value=(NO_OFFERS, 0, "yes")))
    _refuse(chat, monkeypatch, SendMessage, error=_no_network, times=1)
    assert any("stop_ok: yes" in text for text in await chat.say("/panic"))


async def test_stop_button_works_when_the_press_can_not_be_answered(chat, stop, monkeypatch) -> None:  # noqa: F811
    _refuse(chat, monkeypatch, AnswerCallbackQuery, error=_too_old)
    await chat.press(MenuCallback(action="stop").pack())
    stop.assert_awaited_once()


# ---- one sale at a time ----

async def test_two_liquidation_dialogs_sell_once(chat, monkeypatch) -> None:  # noqa: F811
    runs = []

    async def liquidate(_self, _game, include_exclusive):
        runs.append(1)
        await asyncio.sleep(0.05)
        return LIQUIDATED

    monkeypatch.setattr(control.state, "client", MagicMock())
    monkeypatch.setattr(_PositionGuardMixin, "emergency_liquidate_all", liquidate)
    await asyncio.gather(chat.press(YES, message_id=1), chat.press(YES, message_id=2))
    assert len(runs) == 1
    assert any("уже идёт" in text for text in chat.api.shown)
    await chat.press(YES, message_id=3)  # free again after the first one has ended
    assert len(runs) == 2


@pytest.mark.parametrize(("context", "exclusive"), [("liquidate", False), ("liquidate_all", True)])
async def test_only_the_star_button_sells_exclusive_items(chat, monkeypatch, context, exclusive) -> None:  # noqa: F811
    sales = AsyncMock(return_value=LIQUIDATED | {"skipped_exclusive": 7})
    monkeypatch.setattr(control.state, "client", MagicMock())
    monkeypatch.setattr(_PositionGuardMixin, "emergency_liquidate_all", sales)
    shown = await chat.press(ConfirmCallback(action="yes", context=context).pack())
    assert sales.await_args.kwargs == {"include_exclusive": exclusive}
    assert "Пропущено ⭐ exclusive: 7" in shown[-1]


async def test_liquidation_result_is_logged_when_the_report_can_not_be_shown(chat, monkeypatch, caplog) -> None:  # noqa: F811
    monkeypatch.setattr(control.state, "client", MagicMock())

    async def liquidate(_self, _game, include_exclusive):
        _refuse(chat, monkeypatch, EditMessageText, error=_no_network)
        return LIQUIDATED

    monkeypatch.setattr(_PositionGuardMixin, "emergency_liquidate_all", liquidate)
    with caplog.at_level(logging.WARNING):
        shown = await chat.press(YES)
    assert "LIQUIDATION executed" in caplog.text
    assert any("Выставлено или продано: 1" in text for text in shown)  # as a new message


async def test_sell_top_pressed_twice_sells_once(chat, monkeypatch) -> None:  # noqa: F811
    runs = []

    async def sell(_self, max_items):
        runs.append(max_items)
        await asyncio.sleep(0.05)
        return ["a"]

    monkeypatch.setattr(control.state, "sniping_loop", None)
    monkeypatch.setattr(ResalePipeline, "__init__", lambda self, _client: None)
    monkeypatch.setattr(ResalePipeline, "sell_inventory_items", sell)
    await asyncio.gather(
        chat.say("/sell"), chat.press(MenuCallback(action="sell_top").pack()), chat.say("/sell"),
    )
    assert runs == []  # each of them only asks
    await asyncio.gather(chat.press(SELL_YES, message_id=1), chat.press(SELL_YES, message_id=2))
    assert runs == [5]


async def test_second_press_of_sell_is_not_an_internal_error(chat, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(sell_item.state, "client", MagicMock())

    async def sell(_client, _row_id):
        await asyncio.sleep(0.05)
        return {"sold": 1, "reason": "ok", "price": 5.0, "exclusive": False}

    monkeypatch.setattr(sell_item, "_execute_sell_item_once", sell)
    button = SellItemCallback(action="yes", row_id=1).pack()
    await asyncio.gather(chat.press(button), chat.press(button))
    assert not [t for t in chat.api.shown if "Internal error" in t]


# ---- access ----

async def test_nothing_is_shown_in_a_group(chat, stop) -> None:  # noqa: F811
    """A group would show the balance to everybody in it."""
    group = Chat(id=-5, type="group", title="G")
    said = message("/balance", 1).model_copy(update={"chat": group})
    await chat.dp.feed_update(chat.bot, Update(update_id=1, message=said))
    press = CallbackQuery(
        id="1", from_user=User(id=ADMIN, is_bot=False, first_name="A"), chat_instance="1",
        data=MenuCallback(action="stop").pack(), message=said,
    )
    await chat.dp.feed_update(chat.bot, Update(update_id=2, callback_query=press))
    assert chat.api.shown == []
    stop.assert_not_awaited()


# ---- understandable answers ----

async def test_unknown_text_and_button_are_answered(chat) -> None:  # noqa: F811
    assert "/help" in (await chat.say("/balanse"))[0]
    assert "/help" in (await chat.say("hello"))[0]
    await chat.press("btn:balance")  # a button of an old version
    assert chat.api.answered == 1


async def test_strangers_do_not_get_the_hint(chat) -> None:  # noqa: F811
    assert await chat.say("hello", user_id=1) == []


async def test_too_long_item_name_is_explained(chat) -> None:  # noqa: F811
    assert "слишком длинное" in (await chat.say("/test " + "x" * 4000))[-1]


async def test_shadow_without_data_says_so_and_is_not_in_the_menu(chat, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(live_shadow, "_enabled", True)
    text = (await chat.say("/shadow"))[0]
    assert "не подключена" in text and "$" not in text
    assert "/shadow" not in (await chat.say("/help"))[0]
    from src.telegram.control_bot.lifecycle import set_commands

    await set_commands(chat.bot)
    assert "shadow" not in {c.command for c in chat.api.calls[-1].commands}


# ---- 429 and a start without network ----

async def test_answer_refused_with_429_is_sent_again(chat, monkeypatch) -> None:  # noqa: F811
    chat.api.middleware(bot_mod.RetryAfterMiddleware())  # the fixture replaced the session
    refused = _refuse(
        chat, monkeypatch, SendMessage, times=1,
        error=lambda m: TelegramRetryAfter(m, "Too Many Requests", retry_after=0),
    )
    assert "Синхронизация часов" in (await chat.say("/clock"))[0]
    assert len(refused) == 1


async def test_long_429_is_not_waited_for(chat, monkeypatch) -> None:  # noqa: F811
    chat.api.middleware(bot_mod.RetryAfterMiddleware())  # the fixture replaced the session
    _refuse(
        chat, monkeypatch, SendMessage,
        error=lambda m: TelegramRetryAfter(m, "Too Many Requests", retry_after=3600),
    )
    await asyncio.wait_for(chat.say("/clock"), timeout=2)


def _main_with(chat: Chatting, monkeypatch) -> tuple[AsyncMock, AsyncMock]:  # noqa: F811
    polling, shutdown = AsyncMock(), AsyncMock()
    monkeypatch.setattr(bot_mod, "_lazy_bot", lambda: (chat.bot, MagicMock(
        include_router=MagicMock(), resolve_used_update_types=lambda: ["message"], start_polling=polling,
    )))
    monkeypatch.setattr(bot_mod, "on_shutdown", shutdown)
    monkeypatch.setattr(bot_mod, "START_RETRY_S", (0.0, 0.0), raising=False)
    return polling, shutdown


async def test_start_waits_for_the_network(chat, monkeypatch) -> None:  # noqa: F811
    polling, _ = _main_with(chat, monkeypatch)
    refused = _refuse(chat, monkeypatch, DeleteWebhook, error=_no_network, times=3)
    await bot_mod.main()
    assert len(refused) == 3
    polling.assert_awaited_once()


async def test_menu_and_greeting_are_not_needed_to_start(chat, monkeypatch) -> None:  # noqa: F811
    polling, _ = _main_with(chat, monkeypatch)
    monkeypatch.setattr(bot_mod, "set_commands", AsyncMock(side_effect=_no_network(None)))
    monkeypatch.setattr(bot_mod, "on_startup", AsyncMock(side_effect=_no_network(None)))
    await bot_mod.main()
    polling.assert_awaited_once()


async def test_failed_start_still_cleans_up(chat, monkeypatch) -> None:  # noqa: F811
    polling, shutdown = _main_with(chat, monkeypatch)
    _refuse(chat, monkeypatch, DeleteWebhook, error=_too_old)
    with pytest.raises(TelegramBadRequest):
        await bot_mod.main()
    shutdown.assert_awaited_once()
    polling.assert_not_awaited()


def test_stop_labels_are_the_ones_that_bypass_the_throttle() -> None:
    assert {BTN_STOP, BTN_PANIC} <= bot_mod.ThrottlingMiddleware.ALWAYS


def test_bot_is_created_with_the_429_middleware(monkeypatch) -> None:
    monkeypatch.setattr(bot_mod, "_TOKEN", "1:t")
    bot, _ = bot_mod.create_bot()
    assert any(isinstance(m, bot_mod.RetryAfterMiddleware) for m in bot.session.middleware)


@pytest.mark.parametrize("data", [YES, SellItemCallback(action="yes", row_id=1).pack(), SELL_YES])
async def test_a_late_press_does_not_sell(chat, monkeypatch, data) -> None:  # noqa: F811
    monkeypatch.setattr(control.state, "client", MagicMock())
    monkeypatch.setattr(control.state, "sniping_loop", None)
    sales = AsyncMock()
    monkeypatch.setattr(_PositionGuardMixin, "emergency_liquidate_all", sales)
    monkeypatch.setattr(sell_item, "_execute_sell_item_once", sales)
    monkeypatch.setattr(ResalePipeline, "__init__", lambda self, _client: None)
    monkeypatch.setattr(ResalePipeline, "sell_inventory_items", sales)
    _refuse(chat, monkeypatch, AnswerCallbackQuery, error=_too_old)
    assert "НЕ выполнено" in (await chat.press(data))[-1]
    sales.assert_not_awaited()


async def test_daily_report_does_not_take_an_unknown_balance_for_a_minimum() -> None:
    from src.telegram_reporter import TelegramReporter

    db = MagicMock(get_state=lambda key: {"report_min_balance": "0.0", "report_max_balance": "50"}.get(key))
    reporter = TelegramReporter(MagicMock(), db)
    assert "(за всё время): $50.00 - $50.00" in await reporter._report_daily()
    reporter.record_cycle(balance=43.0)
    assert "(за всё время): $43.00 - $50.00" in await reporter._report_daily()


# ---- the trading cycle runs on the same event loop ----

@pytest.mark.parametrize("command", [
    "/inventory", "/profits", "/portfolio", "/daily", "/prices", "/chart", "/pnl", "/balance", "/status",
    "menu:inventory", "menu:profits", "menu:portfolio", "menu:daily",
])
async def test_database_and_charts_stay_off_the_event_loop(chat, monkeypatch, command) -> None:  # noqa: F811
    from src.db.price_history import price_db
    from src.utils import charts

    used: dict[str, set[int]] = {}

    def record(owner, name: str) -> None:
        real = getattr(owner, name)

        def call(*args, **kwargs):
            used.setdefault(name, set()).add(threading.get_ident())
            return real(*args, **kwargs)

        monkeypatch.setattr(owner, name, call)

    for name in ("get_virtual_inventory", "get_recent_sales", "get_total_equity", "get_simulated_cash_delta"):
        record(price_db, name)
    for name in ("generate_equity_chart", "generate_pnl_chart"):
        record(charts, name)
    shown = await (chat.press(command) if command.startswith("menu:") else chat.say(command))
    assert shown and "error" not in shown[-1].lower()
    assert used and all(threading.get_ident() not in threads for threads in used.values()), used


async def test_two_charts_are_drawn_one_after_the_other(chat, monkeypatch) -> None:  # noqa: F811
    from src.utils import charts

    active, most = 0, 0

    def draw(days):
        nonlocal active, most
        active += 1
        most = max(most, active)
        time.sleep(0.03)
        active -= 1

    monkeypatch.setattr(charts, "generate_equity_chart", draw)
    monkeypatch.setattr(charts, "generate_pnl_chart", draw)
    await asyncio.gather(chat.say("/chart"), chat.say("/pnl"))
    assert most == 1


async def test_chart_is_sent_as_a_picture(chat, monkeypatch) -> None:  # noqa: F811
    from src.db.price_history import price_db

    day = 86400
    rows = [{"ts": day * i, "total": 40.0 + i, "cash": 30.0, "assets": 10.0 + i} for i in range(1, 4)]
    monkeypatch.setattr(price_db, "get_equity_snapshots", lambda days: rows)
    for command in ("/chart", "/pnl"):
        await chat.say(command)
        assert chat.api.calls[-1].photo.data.startswith(b"\x89PNG")


async def test_sell_item_waits_for_another_sale(chat, monkeypatch) -> None:  # noqa: F811
    """/liquidate could be selling the same item: two offers for one item."""
    monkeypatch.setattr(control.state, "client", MagicMock())
    sales = AsyncMock(return_value={"sold": 1, "reason": "ok", "price": 5.0, "exclusive": False})
    monkeypatch.setattr(sell_item, "_execute_sell_item_once", sales)
    button = SellItemCallback(action="yes", row_id=1).pack()
    async with sell_item.SALE_LOCK:
        shown = await chat.press(button)
    assert "уже идёт" in shown[-1]
    sales.assert_not_awaited()
    await chat.press(button)
    sales.assert_awaited_once()
