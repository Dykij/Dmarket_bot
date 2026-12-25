"""A lost buy is told from a refunded one by the money the bot cannot explain with its own trades."""

# ruff: noqa: F811  (pytest fixtures are imported by name)
from __future__ import annotations

import math
from unittest.mock import AsyncMock

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.risk.risk_manager import RiskManager
from tests.risk.test_lost_buy_drawdown import CASH, PRICE, TITLE
from tests.risk.test_lost_buy_drawdown import bot as _bot_fixture  # noqa: F401
from tests.risk.test_sale_drawdown import _numbers, _SaleBot, bot  # noqa: F401


def _status(bot: _SaleBot, row: int) -> str:
    return bot.db.state_conn.execute("SELECT status FROM virtual_inventory WHERE id = ?", (row,)).fetchone()[0]


async def _undelivered(bot: _SaleBot, *prices: float, earned: float) -> tuple[list[int], float]:
    """Buys on their way while another item (bought for $1) is sold with a profit of `earned`."""
    await bot.cycle(CASH)
    bot.buy_and_list("other", 1.0, "Other")
    rows = [bot.buy(p, f"Lost {p}") for p in prices]
    cash = CASH - 1.0 - sum(prices)
    await bot.cycle(cash)
    bot.sold("other", earned + 1.5, 0.5)
    cash += earned + 1.0
    for _ in range(3):
        await bot.cycle(cash)
    return rows, cash


async def _close(bot: _SaleBot, rows: list[int], cash: float) -> None:
    for row in rows:
        bot.expire(row)
    bot.client.get_user_inventory = AsyncMock(return_value={"objects": [], "cursor": None})
    await bot._sync_real_inventory("a8db")
    await bot.cycle(cash)
    assert {_status(bot, row) for row in rows} == {"failed"}


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize(("refund", "peak", "drawdown"), [(0.0, 48.91, 6.13), (PRICE, 48.91, 0.0)])
async def test_lost_buy_while_the_account_earns(bot, restart, refund, peak, drawdown) -> None:
    rows, cash = await _undelivered(bot, PRICE, earned=5.0)
    cash += refund
    for _ in range(2):
        await bot.cycle(cash)
    if restart:
        bot.restart()
    await _close(bot, rows, cash)
    _numbers(bot, peak, drawdown)
    halt = bot.risk.buy_halt()
    assert (halt is not None and halt.kind == "soft_halt") if drawdown else halt is None


async def test_profit_as_big_as_the_lost_buy_does_not_hide_it(bot) -> None:
    rows, cash = await _undelivered(bot, 6.58, earned=6.60)
    await _close(bot, rows, cash)
    _numbers(bot, 50.51, 13.03)


async def test_delivered_item_gone_without_a_refund_after_a_profit(bot) -> None:
    await bot.cycle(CASH)
    row = bot.buy()
    bot.db.attach_dm_item_id(row, "item-1")
    bot.buy_and_list("other", 1.0, "Other")
    await bot.cycle(CASH - PRICE - 1.0)
    bot.sold("other", 6.5, 0.5)
    for _ in range(3):
        await bot.cycle(CASH - PRICE + 5.0)
    bot.arrived = []
    await bot.reconcile(CASH - PRICE + 5.0)
    assert _status(bot, row) == "phantom"
    _numbers(bot, 48.91, 6.13)


@pytest.mark.parametrize("one_by_one", [False, True])
async def test_one_of_two_lost_buys_is_refunded(bot, one_by_one) -> None:
    await bot.cycle(CASH)
    rows = [bot.buy(PRICE, "A"), bot.buy(5.0, "B")]
    await bot.cycle(CASH - 8.0)
    for _ in range(3):
        await bot.cycle(CASH - 5.0)
    if one_by_one:
        await _close(bot, rows[1:], CASH - 5.0)
        await _close(bot, rows[:1], CASH - 5.0)
    else:
        await _close(bot, rows, CASH - 5.0)
    _numbers(bot, CASH, 11.39)


async def test_deposit_before_the_buy_is_not_a_refund(bot) -> None:
    await bot.cycle(CASH)
    await bot.cycle(CASH + 5.0)
    row = bot.buy(PRICE, TITLE)
    for _ in range(3):
        await bot.cycle(CASH + 5.0 - PRICE)
    await _close(bot, [row], CASH + 5.0 - PRICE)
    _numbers(bot, 48.91, 6.13)


# An empty inventory: the only item of the account was cancelled


async def _only_item(bot: _SaleBot) -> int:
    await bot.cycle(CASH)
    row = bot.buy()
    bot.db.attach_dm_item_id(row, "item-1")
    await bot.cycle(CASH - PRICE)
    return row


async def _answers(bot: _SaleBot, cash: float, *answers: list | None) -> None:
    for answer in answers:
        bot.client.get_user_inventory_detailed = AsyncMock(return_value=answer)
        bot.deep_scan_counter = 19
        await bot.cycle(cash)


@pytest.mark.parametrize("answers", [([], []), ([], [], None, None, None, None, None), ([], [], [{"itemId": "item-1"}], [], [])])
async def test_few_empty_answers_write_nothing_off(bot, answers) -> None:
    row = await _only_item(bot)
    await _answers(bot, CASH - PRICE, *answers)
    assert _status(bot, row) == "idle"


@pytest.mark.parametrize(("cash", "drawdown"), [(CASH, 0.0), (CASH - PRICE, 6.83)])
async def test_third_empty_answer_is_an_empty_inventory(bot, cash, drawdown) -> None:
    row = await _only_item(bot)
    await _answers(bot, cash, [], None, [], [])
    assert _status(bot, row) == "phantom"
    _numbers(bot, CASH, drawdown)


async def test_item_is_back_after_an_empty_inventory(bot) -> None:
    row = await _only_item(bot)
    await _answers(bot, CASH - PRICE, [], [], [])
    page = {"objects": [{"itemId": "item-1", "title": TITLE, "inMarket": True}], "cursor": None}
    bot.client.get_user_inventory = AsyncMock(return_value=page)
    await bot._sync_real_inventory("a8db")
    await bot.cycle(CASH - PRICE)
    assert _status(bot, row) == "idle"
    _numbers(bot, CASH)


@pytest.mark.parametrize(("answer", "result"), [({"items": []}, []), ({}, None), ({"items": None}, None), (None, None)])
async def test_client_tells_an_empty_inventory_from_no_answer(monkeypatch, answer, result) -> None:
    client = DMarketAPIClient("ab" * 32, "cd" * 32)
    monkeypatch.setattr(client, "make_request", AsyncMock(return_value=answer))
    assert await client.get_user_inventory_detailed("a8db") == result


async def test_one_refund_is_not_counted_for_two_lost_buys(bot) -> None:
    rows, cash = await _undelivered(bot, PRICE, PRICE, earned=5.0)
    for _ in range(2):
        await bot.cycle(cash + PRICE)
    await _close(bot, rows, cash + PRICE)
    _numbers(bot, 48.91, 6.13)


async def test_item_seen_in_the_inventory_starts_the_count_anew(bot) -> None:
    """A deposit made before the item was last seen is not its refund."""
    await bot.cycle(CASH)
    row = bot.buy()
    bot.db.attach_dm_item_id(row, "item-1")
    for cash in (CASH - PRICE, CASH - PRICE, CASH + 2.0, CASH + 2.0):
        await bot.cycle(cash)
    bot.arrived = [("item-1", TITLE)]
    await bot.reconcile(CASH + 2.0)
    bot.arrived = []
    await bot.reconcile(CASH + 2.0)
    assert _status(bot, row) == "phantom"
    _numbers(bot, 48.91, 6.13)


@pytest.mark.parametrize("restart", [False, True])
async def test_refund_during_the_update_of_the_bot(bot, restart) -> None:
    """The state of the older version knows no external money: the refund may be inside already."""
    await bot.cycle(CASH)
    row = bot.buy()
    await bot.cycle(CASH - PRICE)
    bot.risk._external, bot.risk._rises, bot.risk._last_reading = None, {}, None
    bot.risk.save_state_to_db()
    bot.restart()
    for _ in range(2):
        await bot.cycle(CASH)
    if restart:
        bot.restart()
    await _close(bot, [row], CASH)
    _numbers(bot, CASH)


def test_books_of_the_risk_manager(monkeypatch) -> None:
    """The parts that a whole cycle hides: the smaller of two readings, the last reading, a new buy."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    risk = RiskManager(initial_equity_usd=0.0)
    risk._update_equity(CASH)
    risk.settle_equity(CASH)
    risk.track_open_buys({1}, {})
    assert risk._rises == {1: (CASH, 0.0)}  # from its opening, not from the next reading
    risk._update_equity(CASH + 3.0)
    risk.settle_equity(CASH + 3.0)
    assert risk._rises[1][1] == 0.0  # seen once
    risk.settle_equity(CASH + 3.0)
    assert risk._rises[1][1] == pytest.approx(3.0)
    assert risk._last_reading == (frozenset({1}), CASH + 3.0)
    risk._equity_peaks = {frozenset(): CASH}
    assert risk.known_buys() == {1}
    risk.track_open_buys(set(), {1: 3.0})
    assert risk._last_reading == (frozenset(), pytest.approx(CASH))
    risk.track_open_buys({2}, {})
    risk.settle_equity(CASH + 3.0)
    for _ in range(2):
        risk.settle_equity(CASH + 5.0)
    assert risk._rises[2][1] == pytest.approx(2.0)
    risk.confirm_buys({2})
    assert risk._rises[2] == (CASH + 5.0, 0.0)  # growth from before it was seen is no refund
    assert risk._last_reading is not None and risk._last_reading[0] == frozenset()


@pytest.mark.parametrize("closing", ["together", "one by one", "restart between"])
@pytest.mark.parametrize("price", [2.0, PRICE, 5.0])
async def test_two_buys_one_after_another_are_both_refunded(bot, price, closing) -> None:
    """The first refund came before the second buy: it takes nothing from the second refund."""
    await bot.cycle(CASH)
    rows = []
    for title, cost in (("A", PRICE), ("B", price)):
        rows.append(bot.buy(cost, title))
        for cash in (CASH - cost, CASH - cost, CASH, CASH):
            await bot.cycle(cash)
    if closing == "together":
        await _close(bot, rows, CASH)
    else:
        await _close(bot, rows[:1], CASH)
        if closing == "restart between":
            bot.restart()
        await _close(bot, rows[1:], CASH)
    _numbers(bot, CASH)
    assert bot.risk.buy_halt() is None


def test_a_refund_takes_only_the_growth_it_shares(monkeypatch) -> None:
    risk = RiskManager(initial_equity_usd=0.0)
    risk._rises = {
        1: (40.0, math.inf),  # open at the update: how much came back is not known
        2: (40.0, 5.0),
        3: (43.0, 2.0),  # bought after the refund of the first
        4: (41.0, math.inf),
    }
    assert risk._take_refunds({1: 3.0}) == {1: 3.0}
    assert risk._rises == {2: (43.0, 2.0), 3: (43.0, 2.0), 4: (43.0, math.inf)}
