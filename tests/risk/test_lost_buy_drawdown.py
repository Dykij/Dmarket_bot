"""A buy that never arrived or was cancelled later must not leave a false peak: real cycle stages, SQLite and RiskManager."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import Config
from src.core.target_sniping import cycle_orchestrator, inventory, resale_prod
from src.core.target_sniping.cycle_context import CycleContext
from src.core.target_sniping.cycle_orchestrator import CycleOrchestrator
from src.core.target_sniping.inventory import _InventoryMixin
from src.core.target_sniping.resale_prod import _ResaleProdMixin
from src.db import profit_tracker
from src.db.price_history.core import PriceHistoryDB
from src.risk.risk_manager import RiskManager

TITLE = "AK-47 | Redline (Field-Tested)"
CASH, PRICE = 43.91, 3.0


class _Bot(CycleOrchestrator, _InventoryMixin, _ResaleProdMixin):
    """The bot with everything but the balance, the inventory sync and the risk manager cut off."""

    def __init__(self, db: PriceHistoryDB, monkeypatch: pytest.MonkeyPatch) -> None:
        self.db, self.monkeypatch = db, monkeypatch
        self.risk = RiskManager()
        self.client = MagicMock()
        self.deep_scan_counter = self.reprice_counter = 0
        self.resale_cycle_limit = 1
        self.arrived: list[tuple[str, str]] = []
        self.statuses: dict[str, str] = {}

    async def auto_resale(self, game_id: str) -> None:
        objects = [{"itemId": i, "title": t, "inMarket": True} for i, t in self.arrived]
        self.client.get_user_inventory = AsyncMock(return_value={"objects": objects, "cursor": None})
        await self._sync_real_inventory(game_id)
        self._sales_checked = True  # nothing is sold here

    async def reconcile(self, cash: float) -> None:
        """A cycle that also compares the open rows with the real inventory (every 20th one)."""
        # "other" is always there: an empty inventory is not compared
        items = [{"itemId": i, "title": t, "status": self.statuses.get(i, "active")} for i, t in self.arrived]
        self.client.get_user_inventory_detailed = AsyncMock(return_value=[*items, {"itemId": "other", "title": "Z"}])
        self.deep_scan_counter = 19
        await self.cycle(cash)

    async def cycle(self, cash: float) -> None:
        self.monkeypatch.setattr(cycle_orchestrator, "get_account_cash", AsyncMock(return_value=cash))
        ctx = await self._stage_prepare(CycleContext(game_id="a8db"))
        assert ctx.current_equity is not None
        self.risk.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=ctx.current_equity)
        await self._stage_postprocess(ctx)
        self.risk.save_state_to_db()

    def buy(self, price: float = PRICE, title: str = TITLE) -> int:
        self.db.add_virtual_item(title, price)
        return self.db.state_conn.execute("SELECT MAX(id) FROM virtual_inventory").fetchone()[0]

    def expire(self, row_id: int) -> None:
        self.db.state_conn.execute(
            "UPDATE virtual_inventory SET unlock_at = ? WHERE id = ?", (time.time() - 25 * 3600, row_id)
        )
        self.db.state_conn.commit()

    def restart(self) -> None:
        self.risk = RiskManager()

    @property
    def drawdown(self) -> float:
        return self.risk.get_state().current_drawdown_pct

    @property
    def peak(self) -> float:
        return self.risk.get_state().peak_equity_usd


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "DRY_RUN", False)
    inst = PriceHistoryDB(state_db=str(tmp_path / "state.db"), history_db=str(tmp_path / "history.db"))
    monkeypatch.setattr("src.db.price_history.price_db", inst)
    for module in (cycle_orchestrator, inventory, resale_prod):
        monkeypatch.setattr(module, "price_db", inst)
    monkeypatch.setattr(resale_prod, "_get_notifier", lambda: MagicMock(custom=AsyncMock()))
    monkeypatch.setattr(profit_tracker, "db", MagicMock())
    yield _Bot(inst, monkeypatch)
    inst.close()


def _status(bot: _Bot, row_id: int) -> str:
    return bot.db.state_conn.execute("SELECT status FROM virtual_inventory WHERE id = ?", (row_id,)).fetchone()[0]


async def _buy_and_refund(bot: _Bot) -> int:
    await bot.cycle(CASH)
    row = bot.buy()
    await bot.cycle(CASH - PRICE)
    await bot.cycle(CASH)  # the money is back, the row is still open
    return row


async def test_refund_before_closing_leaves_no_drawdown(bot) -> None:
    row = await _buy_and_refund(bot)
    bot.expire(row)
    await bot.cycle(CASH)
    assert _status(bot, row) == "failed"
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(0.0, abs=1e-6))
    await bot.cycle(CASH)
    assert bot.risk.buy_halt() is None


async def test_refund_after_closing_clears_the_drawdown(bot) -> None:
    await bot.cycle(CASH)
    row = bot.buy()
    await bot.cycle(CASH - PRICE)
    bot.expire(row)
    await bot.cycle(CASH - PRICE)
    assert bot.drawdown == pytest.approx(6.83, abs=0.01)
    await bot.cycle(CASH)
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(0.0, abs=1e-6))
    assert bot.risk.buy_halt() is None


async def test_money_that_never_came_back_is_a_real_loss(bot) -> None:
    await bot.cycle(CASH)
    row = bot.buy()
    await bot.cycle(CASH - PRICE)
    bot.expire(row)
    for _ in range(3):
        await bot.cycle(CASH - PRICE)
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(6.83, abs=0.01))
    halt = bot.risk.buy_halt()
    assert halt is not None and halt.kind == "soft_halt"


@pytest.mark.parametrize("restart_before_closing", [True, False])
async def test_restart_keeps_the_right_peak(bot, restart_before_closing) -> None:
    row = await _buy_and_refund(bot)
    if restart_before_closing:
        bot.restart()
    bot.expire(row)
    await bot.cycle(CASH)
    bot.restart()
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(0.0, abs=1e-6))


async def test_crash_right_after_closing_does_not_keep_the_false_peak(bot) -> None:
    row = await _buy_and_refund(bot)
    bot.expire(row)
    await bot.auto_resale("a8db")  # closed in the DB, the risk state was not saved again
    bot.restart()
    await bot.cycle(CASH)
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(0.0, abs=1e-6))


async def test_lost_buy_next_to_another_one_on_its_way(bot) -> None:
    """Growth seen while two buys were on their way stays in the peak; only the lost price leaves it."""
    await bot.cycle(CASH)
    lost, other = bot.buy(), bot.buy(5.0, "Other")
    await bot.cycle(CASH - 8.0)
    await bot.cycle(CASH - 8.0 + 2.0)  # a profit of $2
    await bot.cycle(CASH - 5.0 + 2.0)  # the refund of the lost buy
    bot.expire(lost)
    await bot.cycle(CASH - 5.0 + 2.0)
    assert (_status(bot, lost), _status(bot, other)) == ("failed", "idle")
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH + 2.0), pytest.approx(0.0, abs=1e-6))
    await bot.cycle(CASH - 5.0 - 1.0)  # a real loss of $3 after that
    assert bot.drawdown == pytest.approx(3.0 / 45.91 * 100, abs=0.01)


async def test_delivered_buy_keeps_the_peak(bot) -> None:
    await bot.cycle(CASH)
    row = bot.buy()
    await bot.cycle(CASH - PRICE + 2.0)
    bot.arrived = [("item-1", TITLE)]
    await bot.cycle(CASH - PRICE + 2.0)
    bot.expire(row)
    await bot.cycle(CASH - PRICE - 1.0)
    assert _status(bot, row) == "idle"
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH + 2.0), pytest.approx(3.0 / 45.91 * 100, abs=0.01))


# Delivered first, gone from the inventory later: the row becomes `phantom`


async def _delivered(bot: _Bot) -> int:
    await bot.cycle(CASH)
    row = bot.buy()
    bot.arrived = [("item-1", TITLE)]
    await bot.cycle(CASH - PRICE)
    await bot.reconcile(CASH - PRICE)
    return row


@pytest.mark.parametrize("restart", [False, True])
async def test_refund_before_the_write_off_leaves_no_drawdown(bot, restart) -> None:
    row = await _delivered(bot)
    bot.arrived = []
    await bot.cycle(CASH)  # the money is back, the row is still open
    if restart:
        bot.restart()
    await bot.reconcile(CASH)
    assert _status(bot, row) == "phantom"
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(0.0, abs=1e-6))
    assert bot.risk.buy_halt() is None


async def test_crash_right_after_the_write_off(bot) -> None:
    row = await _delivered(bot)
    bot.arrived = []
    await bot.cycle(CASH)
    bot.db.update_virtual_status(row, "phantom")  # written off, the risk state was not saved again
    bot.restart()
    await bot.cycle(CASH)
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(0.0, abs=1e-6))


@pytest.mark.parametrize("status", ["reverted", "sold"])
async def test_item_shown_as_gone_does_not_confirm_the_false_peak(bot, status) -> None:
    row = await _delivered(bot)
    bot.statuses["item-1"] = status
    await bot.cycle(CASH)
    await bot.reconcile(CASH)
    bot.arrived = []
    await bot.reconcile(CASH)
    assert _status(bot, row) == "phantom"
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(0.0, abs=1e-6))


async def test_item_gone_without_a_refund_is_a_real_loss(bot) -> None:
    """Also when the account grew while the item was held: that peak was confirmed."""
    row = await _delivered(bot)
    await bot.cycle(CASH - PRICE + 5.0)
    await bot.cycle(CASH - PRICE + 5.0)
    await bot.reconcile(CASH - PRICE + 5.0)
    bot.arrived = []
    await bot.reconcile(CASH - PRICE + 5.0)
    assert _status(bot, row) == "phantom"
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH + 5.0), pytest.approx(3.0 / 48.91 * 100, abs=0.01))
    halt = bot.risk.buy_halt()
    assert halt is not None and halt.kind == "soft_halt"


async def test_item_that_comes_back_does_not_erase_an_earlier_loss(bot) -> None:
    row = await _delivered(bot)
    await bot.cycle(CASH - PRICE - 1.0)
    before = bot.drawdown
    here, bot.arrived = bot.arrived, []
    await bot.reconcile(CASH - PRICE - 1.0)
    assert _status(bot, row) == "phantom"
    bot.arrived = here
    await bot.cycle(CASH - PRICE - 1.0)
    assert _status(bot, row) == "idle"
    assert (bot.peak, bot.drawdown) == (pytest.approx(CASH), pytest.approx(before))


async def test_refund_and_write_off_between_two_updates_leave_no_false_maximum(bot) -> None:
    row = await _delivered(bot)
    bot.arrived = []
    await bot.reconcile(CASH)  # the refund and the missing item are seen at the same moment
    assert _status(bot, row) == "phantom"
    assert bot.drawdown == pytest.approx(0.0, abs=1e-6)
    assert bot.risk.get_state().max_drawdown_pct == pytest.approx(0.0, abs=1e-6)
