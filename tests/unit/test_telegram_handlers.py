"""Every command and button of the control bot, through the real aiogram dispatcher.

The Bot API double refuses what Telegram refuses (see telegram_harness.py): the handlers used to
be tested with mocks that accept anything, while /status, /cancel and the TEST button did not work.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.analytics.self_reflection import ReflectionResult, self_reflection
from src.config import Config
from src.db.price_history import price_db
from src.telegram.control_bot import bot as bot_mod
from src.telegram.control_bot import resilience
from src.telegram.control_bot.callback_data import MenuCallback
from src.telegram.control_bot.commands import test as test_cmd
from src.telegram.control_bot.formatters import code_md, escape_md
from src.telegram.control_bot.keyboards import BTN_PANIC, BTN_TEST
from tests.unit.telegram_harness import ADMIN, ApiDouble, Chatting, commands_in, message, rendered

NAME = "★ Karambit | Case_Hardened [x] `y` (Field-Tested)"
ITEM = {
    "id": 1, "hash_name": NAME, "buy_price": 4.0, "unlock_at": 0.0, "exclusive": 1,
    "strategy": "demand", "profit": None, "fee_paid": None,
}
EQUITY = {"cash": 39.0, "frozen": 2.0, "available": 37.0, "assets": 4.0, "total": 43.0, "count": 1}


class _Client:
    BALANCE_IGNORES_SIMULATED_TRADES = True

    async def get_real_balance(self) -> float:
        return 43.0

    async def close(self) -> None: ...


def _state_module():
    import importlib

    return importlib.import_module("src.telegram.control_bot.state")


@pytest.fixture
def chat(monkeypatch) -> Chatting:
    state_mod = _state_module()
    monkeypatch.setattr(state_mod, "_ADMIN_IDS", {ADMIN})
    monkeypatch.setattr(bot_mod, "_TOKEN", "1:t")
    monkeypatch.setattr(Config, "DRY_RUN", True)
    monkeypatch.setattr(resilience, "DMarketAPIClient", lambda *_: _Client())
    monkeypatch.setattr(price_db, "get_simulated_cash_delta", lambda: -4.0, raising=False)
    monkeypatch.setattr(price_db, "get_total_equity", lambda cash: EQUITY | {"cash": cash, "total": cash + 4.0})
    monkeypatch.setattr(price_db, "get_virtual_inventory", lambda status="idle", only_unlocked=False: [ITEM] if status == "idle" else [])
    monkeypatch.setattr(price_db, "get_recent_sales", lambda _since: [ITEM | {"profit": 1.0}, ITEM | {"profit": -0.5}])
    monkeypatch.setattr(bot_mod.ThrottlingMiddleware, "__init__", lambda self, rate_limit=0.0: setattr(self, "rate_limit", 0.0) or setattr(self, "_user_last", {}))
    bot, dp = bot_mod.create_bot()
    bot_mod.master_router._parent_router = None  # a router belongs to one dispatcher only
    dp.include_router(bot_mod.master_router)
    api = ApiDouble()
    bot.session = api
    yield Chatting(bot, dp, api)
    bot_mod.master_router._parent_router = None


INFO_COMMANDS = [
    "/start", "/help", "/settings", "/status", "/balance", "/inventory", "/profits", "/portfolio",
    "/daily", "/analyze", "/prices", "/clock", "/chart", "/pnl", "/shadow", "/liquidate",
    "/sell_item", "/cancel", "/test", BTN_TEST,
]


@pytest.mark.parametrize("command", INFO_COMMANDS)
async def test_command_is_answered_with_text_telegram_accepts(chat: Chatting, command: str) -> None:
    shown = await chat.say(command)
    assert shown
    assert "Internal error" not in "\n".join(shown)
    assert "\\" not in "\n".join(shown)  # a backslash that Telegram did not take for an escape


@pytest.mark.parametrize(
    "action", ["balance", "inventory", "profits", "portfolio", "daily", "analyze", "refresh_status"]
)
async def test_button_works_twice_and_stops_spinning(chat: Chatting, action: str) -> None:
    for _ in range(2):  # the second press changes nothing: Telegram answers "message is not modified"
        chat.api.calls.clear()
        shown = await chat.press(MenuCallback(action=action).pack())
        assert not [t for t in shown if "error" in t.lower() or "failed" in t.lower()]
        assert type(chat.api.calls[0]).__name__ == "AnswerCallbackQuery"


async def test_portfolio_and_daily_count_the_cash(chat: Chatting) -> None:
    assert "Капитал всего: $43.00" in (await chat.say("/portfolio"))[0]
    daily = (await chat.say("/daily"))[0]
    assert "Капитал всего: $43.00" in daily and "прибыльных: 1, 50%" in daily


async def test_dry_run_balance_shows_both_the_real_and_the_simulated_cash(chat: Chatting) -> None:
    text = (await chat.say("/balance"))[0]
    assert "Наличные: $39.00" in text and "На DMarket сейчас: $43.00" in text and "Капитал всего: $43.00" in text


async def test_analysis_shows_the_calculated_values(chat: Chatting, monkeypatch) -> None:
    report = ReflectionResult(
        sharpe_ratio=1.5, max_drawdown=0.2, win_rate=0.6, avg_profit_per_trade=0.37,
        total_trades_analyzed=12, confidence=0.7,
    )
    monkeypatch.setattr(self_reflection, "analyze_recent_trades", AsyncMock(return_value=report))
    for text in ((await chat.say("/analyze"))[-1], (await chat.press("menu:analyze"))[-1]):
        for part in ("Макс. просадка: 20.0%", "Доля прибыльных: 60.0%", "Всего сделок: 12", "$+0.37"):
            assert part in text


async def test_test_dialog(chat: Chatting, monkeypatch) -> None:
    tested: list[str] = []

    async def record(_message, name: str) -> None:
        tested.append(name)

    monkeypatch.setattr(test_cmd, "_do_test", record)
    await chat.say(BTN_TEST)
    assert "Синхронизация часов" in (await chat.say("/clock"))[0]  # a command is not an item name
    await chat.say("AK-47 | Redline (Field-Tested)")
    await chat.say("not in the dialog any more")
    assert tested == ["AK-47 | Redline (Field-Tested)"]
    await chat.say("/test")
    assert await chat.say("/cancel") == ["✅ Отменено."]
    await chat.say("AWP | Asiimov (Field-Tested)")
    assert len(tested) == 1


async def test_item_is_looked_up_by_title(chat: Chatting, monkeypatch) -> None:
    title = "AK-47 | Redline (Field-Tested)"
    client = MagicMock(close=AsyncMock())
    client.get_market_items_v2 = AsyncMock(
        return_value={"items": [{"attributes": {"title": title}, "priceCents": 1234}]}
    )
    client.get_aggregated_prices = AsyncMock(return_value={title: {"best_ask": 12.34, "best_bid": 11.0}})
    monkeypatch.setattr(test_cmd, "DMarketAPIClient", lambda *_: client)
    shown = await chat.say("/test " + title.lower())
    assert client.get_market_items_v2.await_args.kwargs["title"] == title.lower()
    assert "Лучший спрос (bid): $11.00" in shown[-1]


async def test_strangers_get_nothing(chat: Chatting) -> None:
    assert await chat.say("/status", user_id=1) == []
    assert await chat.press("menu:balance", user_id=1) == []


async def test_menu_lists_every_command_of_the_help(chat: Chatting) -> None:
    from src.telegram.control_bot.lifecycle import set_commands

    await set_commands(chat.bot)
    menu = {c.command for c in chat.api.calls[-1].commands}
    assert commands_in((await chat.say("/help"))[0]) <= menu


async def test_panic_is_never_throttled() -> None:
    throttle = bot_mod.ThrottlingMiddleware(rate_limit=60)
    handler = AsyncMock()
    for text in ("/balance", "/balance", BTN_PANIC, "/panic", "/stop_bot"):
        await throttle(handler, message(text, 1), {})
    assert [c.args[0].text for c in handler.await_args_list] == ["/balance", BTN_PANIC, "/panic", "/stop_bot"]


def test_legacy_markdown_escaping() -> None:
    text = "v16.2 (a-b) $1.50 _x_ *y* `z` [w]"
    assert rendered(escape_md(text)) == text
    assert rendered(code_md("a_b*c`d[e")) == "a_b*c'd[e"


async def test_old_updates_are_dropped_and_goodbye_is_sent_once(chat: Chatting, monkeypatch) -> None:
    order: list[str] = []
    monkeypatch.setattr(bot_mod, "_lazy_bot", lambda: (chat.bot, MagicMock(
        include_router=MagicMock(), resolve_used_update_types=lambda: ["message"],
        start_polling=AsyncMock(side_effect=RuntimeError("polling died")),
    )))
    monkeypatch.setattr(type(chat.bot), "delete_webhook", AsyncMock(side_effect=lambda **kw: order.append(str(kw))))
    monkeypatch.setattr(bot_mod, "set_commands", AsyncMock())
    monkeypatch.setattr(bot_mod, "on_startup", AsyncMock())
    monkeypatch.setattr(bot_mod, "on_shutdown", AsyncMock(side_effect=lambda _bot: order.append("bye")))
    with pytest.raises(RuntimeError):  # the launcher must see a non-zero exit code
        await bot_mod.main()
    assert order == ["{'drop_pending_updates': True}", "bye"]


@pytest.fixture
def crashed(monkeypatch):
    state_mod = _state_module()

    class _Loop:
        def __init__(self, client) -> None: ...

        async def start(self) -> None:
            raise RuntimeError("boom")

    alerts = AsyncMock()
    from src.telegram.notifier import notifier

    monkeypatch.setattr(notifier, "crash", alerts)
    monkeypatch.setattr(state_mod, "SnipingLoop", _Loop)
    monkeypatch.setattr(state_mod, "DMarketAPIClient", lambda *_: MagicMock(close=AsyncMock()))
    return SimpleNamespace(state=state_mod.BotState(), alerts=alerts)


async def _wait_for_crash(state) -> None:
    await state.start()
    deadline = time.time() + 1
    while not state.sniping_task.done() and time.time() < deadline:
        await asyncio.sleep(0)
    await asyncio.sleep(0.01)


async def test_crashed_loop_is_reported_and_not_shown_as_running(crashed) -> None:
    await _wait_for_crash(crashed.state)
    assert (await crashed.state.status())["is_running"] is False
    crashed.alerts.assert_awaited_once()
    assert "boom" not in crashed.alerts.await_args.args[0]


async def test_crashed_loop_can_be_stopped_and_started(crashed) -> None:
    await _wait_for_crash(crashed.state)
    client = crashed.state.client
    assert await crashed.state.start() is True
    client.close.assert_awaited_once()
    await _wait_for_crash(crashed.state)
    assert await crashed.state.stop() is True
    assert crashed.state.client is None


@pytest.mark.parametrize("action", ["start", "stop"])
async def test_the_log_names_who_pressed_start_or_stop(chat: Chatting, monkeypatch, caplog, action) -> None:
    """Under STATUS ``callback.message`` is the bot's own message: its author is not the admin."""
    for name in ("start", "stop"):
        monkeypatch.setattr(_state_module().state, name, AsyncMock(return_value=True))
    caplog.set_level("INFO", logger="TelegramControl.commands.control")
    await chat.press(MenuCallback(action=action).pack())
    assert [r.message for r in caplog.records if " by admin " in r.message][0].endswith(f"by admin {ADMIN}")
