"""Is the money DMarket holds after a sale inside `usd`? The bot finds out from its own balance answers."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core import held_money
from src.core.target_sniping import resale_prod
from src.core.target_sniping.cycle_context import CycleContext
from src.core.target_sniping.execution_prepare import _BatchPrepareMixin
from src.telegram import notifier as notifier_module
from tests.risk.test_lost_buy_drawdown import CASH, PRICE
from tests.risk.test_lost_buy_drawdown import bot as _bot_fixture  # noqa: F401
from tests.risk.test_sale_drawdown import NET, _numbers, _SaleBot
from tests.risk.test_sale_drawdown import bot as sale_bot  # noqa: F401

AFTER = CASH - PRICE  # the money after the buy


class _HeldBot(_SaleBot):
    """The balance goes through the real client: only its request is stubbed."""

    async def step(self, usd: float, held: float | None = 0.0, error: Exception | None = None) -> None:
        answer = {"usd": str(round(usd * 100))}
        if held is not None:
            answer["usdTradeProtected"] = str(round(held * 100))
        self.client.make_request = AsyncMock(return_value=answer, side_effect=error)
        ctx = await self._stage_prepare(CycleContext(game_id="a8db"))
        self.risk.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=ctx.current_equity)
        await self._stage_postprocess(ctx)
        self.risk.save_state_to_db()

    def restart(self) -> None:
        super().restart()
        self.__dict__.pop("_held", None)


@pytest.fixture
def bot(sale_bot, monkeypatch):  # noqa: F811
    sale_bot.__class__ = _HeldBot
    sale_bot.client = DMarketAPIClient("ab" * 32, "cd" * 32)
    monkeypatch.setattr(held_money, "price_db", sale_bot.db)
    monkeypatch.setattr("src.core.cash.price_db", sale_bot.db)
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance", None)
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance_ts", 0.0)
    sale_bot.told = AsyncMock(return_value=True)
    monkeypatch.setattr(notifier_module.notifier, "accept", sale_bot.told)
    return sale_bot


async def _sell(bot: _HeldBot) -> None:
    await bot.step(CASH)
    await bot.step(CASH)
    bot.buy_and_list("off-1")
    await bot.step(AFTER)
    await bot.step(AFTER)
    bot.sold("off-1")


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize(("inside", "word"), [(True, "входят"), (False, "не входят")])
async def test_held_money_is_no_drawdown(bot, restart, inside, word) -> None:
    await _sell(bot)
    during = AFTER + NET if inside else AFTER
    for _ in range(2):
        await bot.step(during, NET)
    if restart:
        bot.restart()
    for _ in range(2):
        await bot.step(during, NET)
        _numbers(bot, 44.15)
    for _ in range(3):
        await bot.step(AFTER + NET, 0.0)
        _numbers(bot, 44.15)
    assert bot.risk.buy_halt() is None
    bot.told.assert_awaited_once()
    assert f" {word} " in bot.told.await_args.args[0]


async def test_buy_in_the_cycle_of_the_sale(bot) -> None:
    await _sell(bot)
    bot.buy(2.0, "New")
    for _ in range(3):
        await bot.step(AFTER - 2.0, NET)
    _numbers(bot, 44.15)
    assert bot._held.verdict == "outside"


async def test_real_loss_while_money_is_held(bot) -> None:
    await _sell(bot)
    for _ in range(3):
        await bot.step(AFTER, NET)
    await bot.step(AFTER - 3.0, NET)
    _numbers(bot, 44.15, 6.80)


async def test_deposit_together_with_the_sale_leaves_it_unknown(bot) -> None:
    await _sell(bot)
    for _ in range(3):
        await bot.step(AFTER + 1.11, NET)
    assert bot._held.verdict == ""
    assert bot.peak == pytest.approx(CASH)
    bot.told.assert_not_awaited()
    for _ in range(2):
        await bot.step(AFTER + 1.11 + NET, 0.0)
    assert bot._held.verdict == "outside"
    _numbers(bot, 45.26)


@pytest.mark.parametrize("held", [None, "bad"])
async def test_answer_without_the_field_works_as_before(bot, held) -> None:
    await _sell(bot)
    for _ in range(3):
        await bot.step(AFTER + NET, None)
    _numbers(bot, 44.15)
    bot.client.make_request = AsyncMock(return_value={"usd": "4415", "usdTradeProtected": held})
    assert await bot.client.get_real_balance() == 44.15
    assert bot.client.last_balance == (44.15, None)


async def test_cached_balance_does_not_raise_the_peak(bot, monkeypatch) -> None:
    for _ in range(2):
        await bot.step(CASH)
    monkeypatch.setattr(DMarketAPIClient, "_cached_balance", CASH + 5.0)
    for _ in range(3):
        await bot.step(0.0, error=TimeoutError("down"))
    assert bot.risk.get_state().current_equity_usd == pytest.approx(CASH + 5.0)
    assert bot.peak == pytest.approx(CASH)


async def test_dry_run_only_remembers_the_answer(bot, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", True)
    await bot.step(CASH)
    await bot.step(CASH, NET)
    assert bot._held.verdict == "outside"
    _numbers(bot, CASH)
    bot.told.assert_not_awaited()


@pytest.mark.parametrize(("verdict", "available"), [("outside", 30.0), ("inside", 30.0 - 3.6)])
async def test_held_money_is_not_taken_from_the_available_cash_twice(bot, monkeypatch, verdict, available) -> None:
    """Outside of `usd` it is not there to be subtracted, and it never makes a buy bigger."""
    from src.core.target_sniping import execution_prepare

    monkeypatch.setattr(execution_prepare, "price_db", bot.db)
    bot.buy_and_list("off-1")
    bot.db.record_virtual_sale(1, 3.6, 0.36)
    bot.db.set_funds_hold(1, 4e9)

    class _Buyer(_BatchPrepareMixin):
        risk = MagicMock()
        _failed_offer_ids: dict = {}
        _permanent_failures: set = set()
        _held = held_money.HeldMoney(verdict=verdict, base=35.0, held=NET)

    buyer = _Buyer()
    _, cash = await buyer._prepare_execution_batch(
        instant_buys=[], current_balance=30.0, game_id="a8db", total_cash_usd=35.0
    )
    assert cash == pytest.approx(available)
    assert buyer._batch_equity_usd == 35.0  # the size of a buy is counted from it
    seen = buyer.risk._update_equity.call_args.args[0]
    assert seen == pytest.approx(35.0 + (NET if verdict == "outside" else 0.0))


@pytest.mark.parametrize(("verdict", "kind"), [("outside", None), ("inside", "low_cash")])
async def test_buy_limit_does_not_take_the_held_money_twice(monkeypatch, verdict, kind) -> None:
    from src.core.target_sniping.scheduler import _SchedulerMixin

    for name, value in {"MIN_PRICE_USD": 0.50, "BALANCE_RESERVE_USD": 5.0, "DRY_RUN": False}.items():
        monkeypatch.setattr(Config, name, value)
    totals = {"count": 0, "assets": 0.0, "frozen": 37.6}
    monkeypatch.setattr("src.db.price_history.price_db.get_total_equity", lambda cash: totals)
    loop = _SchedulerMixin()
    loop.risk = MagicMock()
    loop.risk.get_state.return_value.current_drawdown_pct = 0.0
    loop.liquidity = MagicMock(rust_budget_pct=0.5, daily_limit_pct=0.15)
    loop.liquidity.get_today_spend = lambda: 0.0
    loop._last_balance = 43.0
    loop._held = held_money.HeldMoney(verdict=verdict, base=43.0, held=37.6)
    halt = await loop._buy_limit()
    assert (halt.kind if halt else None) == kind


async def test_refused_message_is_sent_again_and_only_once(bot) -> None:
    bot.told.return_value = False
    await _sell(bot)
    await bot.step(AFTER, NET)
    refused = bot.told.await_count
    assert refused >= 1
    bot.told.return_value = True
    for _ in range(3):
        await bot.step(AFTER, NET)
    assert bot.told.await_count == refused + 1


async def test_buy_checks_see_the_equity_with_the_held_money(bot) -> None:
    await _sell(bot)
    for _ in range(3):
        await bot.step(AFTER, NET)
    ctx = await bot._stage_prepare(CycleContext(game_id="a8db"))
    assert ctx.current_equity == pytest.approx(44.15)
    assert ctx.current_balance == pytest.approx(AFTER)  # the money for buys is not larger


async def test_reverted_sale_does_not_turn_the_answer_over(bot) -> None:
    """Money outside of `usd` disappears without a trace there too: it is not a release."""
    await bot.step(CASH)
    bot.buy_and_list("off-1")
    bot.buy_and_list("off-2")
    await bot.step(CASH - 2 * PRICE)
    bot.sold("off-1")
    bot.sold("off-2")
    for _ in range(3):
        await bot.step(CASH - 2 * PRICE, 2 * NET)
    await bot.step(CASH - 2 * PRICE, NET)  # the first sale is reverted
    assert bot._held.verdict == "outside"
    bot.told.assert_awaited_once()


def test_release_tells_while_nothing_is_known(monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    unknown = held_money.HeldMoney(base=40.0, held=NET)
    assert unknown.unclear
    assert unknown.seen(40.0, 0.0).verdict == "inside"
    assert unknown.seen(40.0 + NET, 0.0).verdict == "outside"
    assert unknown.seen(41.0, 0.0).verdict == ""


async def test_unclear_held_money_does_not_raise_the_peak(bot) -> None:
    await bot.step(CASH, NET)  # held before the first answer
    for _ in range(3):
        await bot.step(CASH + 5.0, NET)
    assert bot._held.unclear
    assert bot.peak == pytest.approx(CASH)


async def test_release_of_held_money_is_not_a_refund(bot) -> None:
    """The external money holds the held part, so its payout does not look like a returned price."""
    await _sell(bot)
    bot.buy(PRICE, "Lost")
    for _ in range(3):
        await bot.step(AFTER - PRICE, NET)
    lost_row = bot.db.state_conn.execute("SELECT MAX(id) FROM virtual_inventory").fetchone()[0]
    for _ in range(3):
        await bot.step(AFTER - PRICE + NET, 0.0)
    assert bot.risk._rises[lost_row][1] == pytest.approx(0.0, abs=0.005)


async def test_answer_without_the_closed_list_checks_nothing(bot) -> None:
    bot.buy_and_list("off-1")
    for answer, read in [({}, False), (None, False), ({"Trades": None, "Total": "0"}, True), ({"Trades": []}, True)]:
        bot.client.make_request = AsyncMock(return_value=answer)
        bot._sales_checked = False
        await resale_prod._ResaleProdMixin._check_external_sales(bot, "a8db")
        assert bot._sales_checked is read, answer


async def test_check_before_the_buy_sees_the_held_money(bot, monkeypatch) -> None:
    """Without it the equity of pre_trade_check lacks the sale money: a false drawdown of 7%."""
    from src.core.target_sniping import execution_prepare

    monkeypatch.setattr(execution_prepare, "price_db", bot.db)
    offer = {"offerId": "o1", "priceCents": 100}

    class _Buyer(_BatchPrepareMixin):
        client = MagicMock(get_market_items_v2=AsyncMock(return_value={"items": [offer]}))
        risk = MagicMock()
        _failed_offer_ids: dict = {}
        _permanent_failures: set = set()
        _held = held_money.HeldMoney(verdict="outside", base=43.0, held=NET)

    buyer = _Buyer()
    buyer.risk.pre_trade_check.return_value = MagicMock(allowed=False, reason="stop here")
    await buyer._prepare_execution_batch(
        instant_buys=[{"title": "New", "base_price": 1.0, "item_id": "o1"}],
        current_balance=38.0, game_id="a8db", total_cash_usd=43.0,
    )
    asked = buyer.risk.pre_trade_check.call_args.kwargs
    assert asked["current_equity_usd"] == pytest.approx(43.0 + NET)
    assert asked["available_cash_usd"] == pytest.approx(38.0)
