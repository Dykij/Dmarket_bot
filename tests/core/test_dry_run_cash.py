"""DRY_RUN: the real balance does not move, so the simulated trades must move the cash of the cycle.

Until 2026-12-22 a simulated buy raised the equity by its price and the simulated sale dropped it
back: 43 -> 47 -> 43 read as an 8.5% drawdown, and the soft halt blocked every later buy.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client import DMarketAPIClient
from src.config import Config
from src.core.target_sniping import cycle_orchestrator as orch_mod
from src.core.target_sniping.cycle_orchestrator import CycleOrchestrator
from src.db.price_history.core import PriceHistoryDB
from src.risk.risk_manager import RiskManager


class _RealBalanceClient:
    """Like the live client: the answer of DMarket, untouched by simulated trades."""

    BALANCE_IGNORES_SIMULATED_TRADES = DMarketAPIClient.BALANCE_IGNORES_SIMULATED_TRADES

    async def get_real_balance(self) -> float:
        return 43.0


@pytest.fixture
def db(tmp_path, monkeypatch):
    inst = PriceHistoryDB(state_db=str(tmp_path / "state.db"), history_db=str(tmp_path / "history.db"))
    monkeypatch.setattr(orch_mod, "price_db", inst)
    monkeypatch.setattr(Config, "DRY_RUN", True)
    yield inst
    inst.close()


def _bot(client) -> MagicMock:
    return MagicMock(client=client)


def _buy(db, title: str, price: float) -> int:
    db.add_virtual_item(title, price)
    return max(int(r["id"]) for r in db.get_virtual_inventory("idle"))


async def _equity(db, bot) -> float:
    return db.get_total_equity(await CycleOrchestrator._cycle_balance(bot))["total"]


async def test_simulated_round_trip_changes_equity_by_the_profit_only(db) -> None:
    bot = _bot(_RealBalanceClient())
    assert await _equity(db, bot) == pytest.approx(43.0)
    row = _buy(db, "A", 4.0)
    assert await CycleOrchestrator._cycle_balance(bot) == pytest.approx(39.0)
    assert await _equity(db, bot) == pytest.approx(43.0)
    db.mark_listed(row, "sim-1", 5.0)
    assert await _equity(db, bot) == pytest.approx(43.0)
    db.record_virtual_sale(row, 5.0, 0.1)
    assert await _equity(db, bot) == pytest.approx(43.9)


async def test_a_profitable_simulated_sale_does_not_halt_the_buys(db) -> None:
    bot, risk = _bot(_RealBalanceClient()), RiskManager()
    risk._peak_equity = 0.0
    row = _buy(db, "A", 4.0)
    risk._update_equity(await _equity(db, bot))
    db.record_virtual_sale(row, 5.0, 0.1)
    check = risk.pre_trade_check(3.0, await _equity(db, bot), available_cash_usd=38.0, item_title="B")
    assert check.allowed, check.reason


async def test_a_simulated_loss_still_counts_as_drawdown(db) -> None:
    bot = _bot(_RealBalanceClient())
    db.record_virtual_sale(_buy(db, "A", 10.0), 6.0, 0.6)
    assert await _equity(db, bot) == pytest.approx(43.0 - 4.6)


async def test_rows_that_were_never_paid_for_do_not_move_the_cash(db) -> None:
    for status in ("phantom", "failed", "pending"):
        db.update_virtual_status(_buy(db, status, 5.0), status)
    assert await CycleOrchestrator._cycle_balance(_bot(_RealBalanceClient())) == pytest.approx(43.0)


async def test_live_mode_and_the_backtest_client_use_the_balance_as_is(db, monkeypatch) -> None:
    _buy(db, "A", 4.0)
    own_cash = _bot(AsyncMock(get_real_balance=AsyncMock(return_value=39.0)))  # moves its own cash
    assert await CycleOrchestrator._cycle_balance(own_cash) == pytest.approx(39.0)
    monkeypatch.setattr(Config, "DRY_RUN", False)
    assert await CycleOrchestrator._cycle_balance(_bot(_RealBalanceClient())) == pytest.approx(43.0)
