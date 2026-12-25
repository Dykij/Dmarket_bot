"""Money and rows change at different moments: one reading must not become the peak.

Real cycle stages, _check_external_sales, SQLite and RiskManager; stubbed client.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import Config
from src.core.target_sniping import resale_prod
from tests.risk.test_lost_buy_drawdown import CASH, PRICE, TITLE, _Bot
from tests.risk.test_lost_buy_drawdown import bot as _bot_fixture  # noqa: F401  (the DB and the patches)

NET = 3.60 - 0.36  # what a sale at $3.60 brings


class _SaleBot(_Bot):
    """Reads the closed offers like the bot does."""

    def reset(self) -> None:
        self.closed: list[dict] = []
        self.closed_error: Exception | None = None
        self.resale_error: Exception | None = None

    async def auto_resale(self, game_id: str) -> None:
        if self.resale_error:
            raise self.resale_error
        self.client.get_user_closed_offers = AsyncMock(
            side_effect=self.closed_error, return_value={"objects": list(self.closed), "cursor": None}
        )
        await self._check_external_sales(game_id)

    def buy_and_list(self, offer: str, price: float = PRICE, title: str = TITLE) -> int:
        row = self.buy(price, title)
        self.db.attach_dm_item_id(row, f"item-{offer}")
        self.db.mark_listed(row, offer, price * 1.2)
        return row

    def sold(self, offer: str, price: float = 3.60, fee: float = 0.36) -> None:
        self.closed.append({"offerId": offer, "status": "successful", "price_usd": price, "fee_usd": fee})


@pytest.fixture
def bot(_bot_fixture, monkeypatch):  # noqa: F811
    monkeypatch.setattr(resale_prod, "_get_notifier", lambda: MagicMock(custom=AsyncMock(), sell=AsyncMock()))
    _bot_fixture.__class__ = _SaleBot
    _bot_fixture.reset()
    return _bot_fixture


def _numbers(bot: _SaleBot, peak: float, drawdown: float = 0.0) -> None:
    assert (bot.peak, bot.drawdown) == (pytest.approx(peak, abs=0.005), pytest.approx(drawdown, abs=0.01))


async def _listed(bot: _SaleBot) -> None:
    await bot.cycle(CASH)
    await bot.cycle(CASH)
    bot.buy_and_list("off-1")
    await bot.cycle(CASH - PRICE)


@pytest.mark.parametrize("restart", ["never", "before", "after"])
async def test_sale_paid_between_two_cycles(bot, restart) -> None:
    await _listed(bot)
    bot.sold("off-1")
    if restart == "before":
        bot.restart()
    await bot.cycle(CASH - PRICE + NET)
    if restart == "after":
        bot.restart()
    assert bot.drawdown == pytest.approx(0.0, abs=1e-6)
    await bot.cycle(CASH - PRICE + NET)
    _numbers(bot, 44.15)
    assert bot.risk.buy_halt() is None


async def test_sale_is_in_the_closed_list_one_cycle_after_the_money(bot) -> None:
    await _listed(bot)
    await bot.cycle(CASH - PRICE + NET)
    bot.sold("off-1")
    for _ in range(3):
        await bot.cycle(CASH - PRICE + NET)
    _numbers(bot, 44.15)
    assert bot.risk.buy_halt() is None


async def test_closed_list_is_not_read_for_three_cycles(bot) -> None:
    await _listed(bot)
    bot.sold("off-1")
    bot.closed_error = OSError("down")
    for _ in range(3):
        await bot.cycle(CASH - PRICE + NET)
    bot.closed_error = None
    for _ in range(2):
        await bot.cycle(CASH - PRICE + NET)
    _numbers(bot, 44.15)
    assert bot.risk.buy_halt() is None


@pytest.mark.parametrize("together", [False, True])
async def test_two_sales(bot, together) -> None:
    await bot.cycle(CASH)
    bot.buy_and_list("off-1")
    bot.buy_and_list("off-2", 4.0, "Other")
    await bot.cycle(CASH - 7.0)
    bot.sold("off-1")
    if not together:
        await bot.cycle(CASH - 7.0 + NET)
    bot.sold("off-2", 5.0, 0.5)
    for _ in range(3):
        await bot.cycle(CASH - 7.0 + NET + 4.5)
    _numbers(bot, 44.65)
    assert bot.risk.buy_halt() is None


async def test_sale_at_a_loss_is_a_drawdown(bot) -> None:
    await _listed(bot)
    bot.sold("off-1", 0.50, 0.05)
    for _ in range(2):
        await bot.cycle(CASH - PRICE + 0.45)
    _numbers(bot, CASH, 5.81)
    halt = bot.risk.buy_halt()
    assert halt is not None and halt.kind == "soft_halt"


async def test_real_loss_after_a_sale(bot) -> None:
    await _listed(bot)
    bot.sold("off-1")
    for _ in range(3):
        await bot.cycle(CASH - PRICE + NET)
    await bot.cycle(CASH - PRICE + NET - 3.0)
    _numbers(bot, 44.15, 6.80)
    halt = bot.risk.buy_halt()
    assert halt is not None and halt.kind == "soft_halt"


async def test_money_for_a_buy_is_taken_one_cycle_later(bot) -> None:
    await bot.cycle(CASH)
    bot.buy()
    await bot.cycle(CASH)
    for _ in range(2):
        await bot.cycle(CASH - PRICE)
    _numbers(bot, CASH)


async def test_growth_that_lasts_two_cycles_is_the_peak(bot) -> None:
    await bot.cycle(CASH)
    for _ in range(2):
        await bot.cycle(CASH + 5.0)
    await bot.cycle(CASH + 1.0)
    _numbers(bot, 48.91, 8.18)


async def test_failed_resale_stage_does_not_raise_the_peak(bot) -> None:
    await bot.cycle(CASH)
    await bot.cycle(CASH)
    bot.resale_error = RuntimeError("down")
    for _ in range(3):
        await bot.cycle(CASH + 5.0)
    _numbers(bot, CASH)  # above the peak, but not below zero
    bot.resale_error = None
    await bot.cycle(CASH + 5.0)
    _numbers(bot, CASH)
    await bot.cycle(CASH + 5.0)
    _numbers(bot, CASH + 5.0)


@pytest.mark.parametrize(("pages", "read"), [
    ([{"objects": [{"offerId": "x"}], "cursor": "2"}, OSError("down")], False),
    ([{"objects": [{"offerId": "x"}], "cursor": "2"}, {"objects": [{"offerId": "y"}], "cursor": "2"}], False),
    ([{"objects": [{"offerId": "x"}], "cursor": "2"}, {"objects": [{"offerId": "y"}], "cursor": None}], True),
    ([{"objects": [{"offerId": "off-1", "status": "unknown"}], "cursor": "2"}], True),
])
async def test_only_a_whole_list_counts_as_checked(bot, pages, read) -> None:
    bot.buy_and_list("off-1")
    bot._sales_checked = False
    bot.client.get_user_closed_offers = AsyncMock(side_effect=pages)
    await bot._check_external_sales("a8db")
    assert bot._sales_checked is read


async def test_dry_run_takes_every_reading(bot, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", True)
    await bot.cycle(CASH)
    await bot.cycle(CASH + 5.0)
    _numbers(bot, CASH + 5.0)
    await bot.cycle(CASH + 1.0)
    _numbers(bot, CASH + 5.0, 8.18)
