"""A reverted sale leaves the win rate and the average win or loss used by Kelly."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.target_sniping import resale_prod
from src.risk.risk_manager import RiskManager


@pytest.fixture
def risk(monkeypatch: pytest.MonkeyPatch) -> RiskManager:
    monkeypatch.setattr(RiskManager, "restore_state_from_db", lambda self: None)
    monkeypatch.setattr(resale_prod, "price_db", MagicMock(run_in_thread=AsyncMock()))
    monkeypatch.setattr(resale_prod, "_get_notifier", lambda: MagicMock(custom=AsyncMock()))
    return RiskManager(daily_loss_limit_usd=100.0)


async def _revert(risk: RiskManager, profit: float, *, counted: bool = True) -> None:
    row = {
        "hash_name": "No such item", "buy_price": 5.0, "profit": profit, "sell_price": 9.99, "dm_offer_id": "o",
    }
    await resale_prod._record_revert(SimpleNamespace(risk=risk), row, counted_as_sale=counted)


async def test_reverted_win_is_forgotten(risk: RiskManager) -> None:
    for pnl in (2.0, 4.0, -1.0):
        risk.record_trade_outcome(pnl, "sell")
    await _revert(risk, 4.0)
    state = risk.get_state()
    assert (state.total_wins, state.total_losses) == (1, 1)
    assert state.win_loss_ratio == pytest.approx(2.0)  # 2.0 / 1.0, not 3.0 / 1.0
    assert state.daily_realized_pnl == pytest.approx(1.0)


async def test_reverted_loss_is_forgotten_but_keeps_the_daily_limit(risk: RiskManager) -> None:
    for pnl in (3.0, -1.0, -2.0):
        risk.record_trade_outcome(pnl, "sell")
    await _revert(risk, -2.0)
    state = risk.get_state()
    assert (state.total_wins, state.total_losses) == (1, 1)
    assert state.win_loss_ratio == pytest.approx(3.0)
    assert state.daily_realized_pnl == pytest.approx(0.0)


async def test_a_sale_never_counted_changes_nothing(risk: RiskManager) -> None:
    risk.record_trade_outcome(2.0, "sell")
    await _revert(risk, 2.0, counted=False)
    assert risk.get_state().total_wins == 1


async def test_only_win_reverted_returns_to_the_empty_statistics(risk: RiskManager) -> None:
    risk.record_trade_outcome(2.0, "sell")
    await _revert(risk, 2.0)
    state = risk.get_state()
    assert (state.total_wins, state.win_rate, state.win_loss_ratio) == (0, 0.55, 1.5)
