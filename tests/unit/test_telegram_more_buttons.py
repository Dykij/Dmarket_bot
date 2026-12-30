"""➕ ЕЩЁ menu and the SELL-TOP confirmation (owner decision 2026-12-22)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.resale_pipeline import ResalePipeline
from src.core.target_sniping import position_guard
from src.telegram.control_bot.callback_data import ConfirmCallback, MenuCallback
from src.telegram.control_bot.commands import control, views
from src.telegram.control_bot.keyboards import BTN_MORE, BTN_SELL_TOP, get_inline_more_kb, get_main_keyboard
from tests.unit.telegram_harness import Chatting
from tests.unit.test_telegram_handlers import chat  # noqa: F401  (fixture)

SELL_YES = ConfirmCallback(action="yes", context="sell_top").pack()
SELL_NO = ConfirmCallback(action="no", context="sell_top").pack()
MORE = ("chart", "pnl", "shadow", "help", "liquidate")


def _last_markup(chat: Chatting):  # noqa: F811
    return list(chat.api._text_of.values())[-1][1]  # pyright: ignore[reportPrivateUsage]  # the double keeps no other record


def _sales(monkeypatch) -> AsyncMock:
    sales = AsyncMock(return_value=["a"])
    monkeypatch.setattr(control.state, "sniping_loop", None)
    monkeypatch.setattr(ResalePipeline, "__init__", lambda self, _client: None)
    monkeypatch.setattr(ResalePipeline, "sell_inventory_items", sales)
    monkeypatch.setattr(position_guard._PositionGuardMixin, "emergency_liquidate_all", sales)  # pyright: ignore[reportPrivateUsage]
    return sales


def test_main_keyboard_has_the_more_button_and_the_menu_has_every_command() -> None:
    labels = [b.text for row in get_main_keyboard().keyboard for b in row]
    assert BTN_MORE in labels and len(labels) == len(set(labels)) == 17
    data = [b.callback_data for row in get_inline_more_kb().inline_keyboard for b in row]
    assert data == [MenuCallback(action=a).pack() for a in MORE]
    assert all(len((d or "").encode()) <= 64 for d in data)  # Telegram: callback_data 1-64 bytes


async def test_more_button_opens_the_menu(chat: Chatting) -> None:  # noqa: F811
    assert "More actions" in (await chat.say(BTN_MORE))[-1]
    assert _last_markup(chat) == get_inline_more_kb()


@pytest.mark.parametrize("action", ["chart", "pnl", "shadow", "help"])
async def test_every_menu_button_answers_like_its_command(chat: Chatting, monkeypatch, action) -> None:  # noqa: F811
    async def no_chart(_name):
        return None

    monkeypatch.setattr(views, "_draw", no_chart)
    by_command = await chat.say(f"/{action}")
    by_button = await chat.press(MenuCallback(action=action).pack())
    assert by_button == by_command and by_button
    assert not [t for t in by_button if "outdated" in t or "Internal error" in t]


async def test_liquidate_button_only_asks(chat: Chatting, monkeypatch) -> None:  # noqa: F811
    sales = _sales(monkeypatch)
    monkeypatch.setattr(control.state, "client", MagicMock())

    async def candidates(_db, _fn):
        return [{"hash_name": "AK-47 | Redline", "buy_price": 10.0}]

    monkeypatch.setattr(position_guard, "_run_db", candidates)
    monkeypatch.setattr(position_guard, "_get_price_db", lambda: None)
    shown = await chat.press(MenuCallback(action="liquidate").pack())
    assert "ПОДТВЕРЖДЕНИЕ ЛИКВИДАЦИИ" in shown[-1]
    sales.assert_not_awaited()


@pytest.mark.parametrize("ask", ["/sell", BTN_SELL_TOP, MenuCallback(action="sell_top").pack()])
async def test_sell_top_asks_and_cancel_sells_nothing(chat: Chatting, monkeypatch, ask) -> None:  # noqa: F811
    sales = _sales(monkeypatch)
    shown = await (chat.press(ask) if ask.startswith("menu:") else chat.say(ask))
    assert "Выставить на продажу до 5" in shown[-1]
    assert _last_markup(chat).inline_keyboard[0][0].callback_data == SELL_YES
    assert "отменена" in (await chat.press(SELL_NO))[-1]
    sales.assert_not_awaited()


async def test_sell_top_yes_lists(chat: Chatting, monkeypatch) -> None:  # noqa: F811
    sales = _sales(monkeypatch)
    await chat.say(BTN_SELL_TOP)
    assert "выставлено предметов: 1" in (await chat.press(SELL_YES))[-1]
    sales.assert_awaited_once_with(max_items=5)


async def test_sell_top_is_refused_during_a_drawdown_freeze(chat: Chatting, monkeypatch) -> None:  # noqa: F811
    sales = _sales(monkeypatch)
    frozen = MagicMock(drawdown_freeze_active=True, current_drawdown_pct=18.5)
    monkeypatch.setattr(control.state, "sniping_loop", MagicMock(risk=MagicMock(get_state=lambda: frozen)))
    assert "Заморозка просадки" in (await chat.say(BTN_SELL_TOP))[-1]
    assert "Заморозка просадки" in (await chat.press(SELL_YES))[-1]  # a dialog opened before the freeze
    sales.assert_not_awaited()
