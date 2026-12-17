"""The risk state survives a restart: limits must not reset because the process was restarted."""

from __future__ import annotations

import json

import pytest

from src.db.price_history import price_db
from src.risk.risk_manager import RiskManager

KEY = "risk_manager_state"


@pytest.fixture(autouse=True)
def _clean_state():
    price_db.save_state(KEY, "")
    yield
    price_db.save_state(KEY, "")


def _losing_manager() -> RiskManager:
    rm = RiskManager()
    rm._peak_equity, rm._current_equity = 200.0, 150.0
    rm._daily_realized_pnl, rm._daily_trade_count, rm._consecutive_losses = -12.5, 7, 3
    rm._drawdown_freeze_active, rm._soft_halt_active = True, True
    rm._total_wins, rm._total_losses, rm._avg_win_usd, rm._avg_loss_usd = 4, 6, 1.5, 2.5
    return rm


def test_same_day_restart_keeps_losses_and_halts() -> None:
    _losing_manager().save_state_to_db()
    rm = RiskManager()
    assert (rm._daily_realized_pnl, rm._daily_trade_count, rm._consecutive_losses) == (-12.5, 7, 3)
    assert rm._drawdown_freeze_active and rm._soft_halt_active
    assert (rm._total_wins, rm._total_losses, rm._avg_win_usd, rm._avg_loss_usd) == (4, 6, 1.5, 2.5)
    assert rm._current_drawdown_pct == pytest.approx(25.0)


def test_next_day_resets_daily_counters_only() -> None:
    _losing_manager().save_state_to_db()
    saved = json.loads(price_db.get_state(KEY))
    price_db.save_state(KEY, json.dumps({**saved, "today": "2000-01-01"}))
    rm = RiskManager()
    assert (rm._daily_realized_pnl, rm._daily_trade_count, rm._consecutive_losses) == (0.0, 0, 0)
    assert rm._peak_equity == 200.0 and rm._drawdown_freeze_active
    assert rm._total_losses == 6


@pytest.mark.parametrize("broken", ["{", "[]", '{"peak_equity": "abc"}'])
def test_unreadable_state_stops_trading(broken: str) -> None:
    price_db.save_state(KEY, broken)
    rm = RiskManager()
    assert rm._drawdown_freeze_active and rm._soft_halt_active


def test_first_start_is_not_halted() -> None:
    rm = RiskManager()
    assert not rm._drawdown_freeze_active and not rm._soft_halt_active
