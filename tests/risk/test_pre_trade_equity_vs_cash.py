"""pre_trade_check: equity (drawdown) vs spendable cash (balance gate).

Regression for bt-v2 M0_43 (2026-12-10): reserve-reduced cash ($38) passed as equity
against a $43 peak looked like an 11.6% drawdown, so soft halt (5%) blocked every buy.
"""

from __future__ import annotations

import pytest

from src.config import Config
from src.risk.risk_manager import RiskManager


def _rm(peak: float) -> RiskManager:
    rm = RiskManager(daily_loss_limit_usd=1000.0, daily_trade_limit=1000, initial_equity_usd=peak)
    rm._update_equity(peak)
    return rm


def test_legacy_cash_as_equity_reproduces_false_soft_halt() -> None:
    """Old call shape: equity = cash net of reserve -> reserve reads as drawdown."""
    rm = _rm(43.0)
    check = rm.pre_trade_check(proposed_size_usd=0.60, current_equity_usd=38.0)
    assert not check.allowed
    assert "Soft-halt" in check.reason


def test_total_equity_with_available_cash_allows_buy() -> None:
    rm = _rm(43.0)
    check = rm.pre_trade_check(
        proposed_size_usd=0.60, current_equity_usd=43.0, available_cash_usd=38.0
    )
    assert check.allowed, check.reason


def test_buy_moves_cash_to_inventory_without_drawdown() -> None:
    """After a $10 buy: cash 33, inventory 10 at cost -> equity still 43."""
    rm = _rm(43.0)
    check = rm.pre_trade_check(
        proposed_size_usd=1.00, current_equity_usd=43.0, available_cash_usd=28.0
    )
    assert check.allowed, check.reason


def test_available_cash_is_not_reduced_by_reserve_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """A $36 item fits $38 spendable cash; the old gate subtracted the reserve twice."""
    monkeypatch.setattr(Config, "BALANCE_RESERVE_USD", 5.0, raising=False)
    rm = _rm(43.0)
    check = rm.pre_trade_check(
        proposed_size_usd=36.0, current_equity_usd=43.0, available_cash_usd=38.0
    )
    assert check.allowed, check.reason


def test_available_cash_gate_still_blocks_unaffordable_buy() -> None:
    rm = _rm(43.0)
    check = rm.pre_trade_check(
        proposed_size_usd=39.0, current_equity_usd=43.0, available_cash_usd=38.0
    )
    assert not check.allowed
    assert "Insufficient balance" in check.reason


def test_real_drawdown_still_triggers_soft_halt() -> None:
    """A real equity loss (43 -> 40.5, 5.8%) must still halt buys."""
    rm = _rm(43.0)
    check = rm.pre_trade_check(
        proposed_size_usd=0.60, current_equity_usd=40.5, available_cash_usd=35.5
    )
    assert not check.allowed
    assert "Soft-halt" in check.reason


def test_legacy_gate_without_available_cash_subtracts_reserve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Callers that do not pass available_cash_usd keep the previous behaviour."""
    monkeypatch.setattr(Config, "BALANCE_RESERVE_USD", 5.0, raising=False)
    rm = _rm(43.0)
    check = rm.pre_trade_check(proposed_size_usd=39.0, current_equity_usd=43.0)
    assert not check.allowed
    assert "Insufficient balance" in check.reason
