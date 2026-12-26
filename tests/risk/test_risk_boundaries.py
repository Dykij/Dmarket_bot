"""Boundary tests for the risk manager, written from the mutation survivors (scripts/mutation_check.py).

Each test sits exactly on a limit: that is where an off-by-one or a > / >= swap changes the decision.
"""

from __future__ import annotations

import logging

import pytest

from src.config import Config
from tests.risk._risk_helpers import _make_manager


@pytest.fixture
def no_freeze(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Config, "DRAWDOWN_FREEZE_ENABLED", False)
    monkeypatch.setattr(Config, "BALANCE_RESERVE_USD", 0.0, raising=False)


def test_position_cap_blocks_exactly_at_the_limit(monkeypatch: pytest.MonkeyPatch, no_freeze) -> None:
    monkeypatch.setenv("MAX_CONCURRENT_POSITIONS", "3")
    m = _make_manager()
    below = m.pre_trade_check(10.0, 1000.0, current_position_count=2)
    at = m.pre_trade_check(10.0, 1000.0, current_position_count=3)
    assert below.allowed
    assert not at.allowed
    assert at.triggered_halt is True


def test_balance_gate_allows_a_trade_equal_to_equity(no_freeze) -> None:
    m = _make_manager()
    assert m.pre_trade_check(50.0, 50.0).allowed
    assert not m.pre_trade_check(50.01, 50.0).allowed


def test_max_drawdown_blocks_exactly_at_fifteen_percent(no_freeze) -> None:
    m = _make_manager(max_drawdown_pct=15.0, soft_halt_drawdown_pct=5.0, initial_equity_usd=100.0)
    result = m.pre_trade_check(1.0, 85.0)
    assert not result.allowed
    assert "Max drawdown hit" in result.reason
    assert result.triggered_halt is True


def test_soft_halt_starts_exactly_at_five_percent(no_freeze) -> None:
    m = _make_manager(max_drawdown_pct=15.0, soft_halt_drawdown_pct=5.0, initial_equity_usd=100.0)
    assert m.pre_trade_check(1.0, 95.0).allowed is False
    assert m.get_state().soft_halt_active is True


def test_drawdown_freeze_flag_is_set_only_for_a_real_buy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Config, "DRAWDOWN_FREEZE_ENABLED", True)
    monkeypatch.setattr(Config, "DRAWDOWN_FREEZE_THRESHOLD", 0.10)
    monkeypatch.setattr(Config, "BALANCE_RESERVE_USD", 0.0, raising=False)
    m = _make_manager(max_drawdown_pct=50.0, soft_halt_drawdown_pct=49.0, initial_equity_usd=100.0)

    zero = m.pre_trade_check(0.0, 90.0)
    assert not (zero.allowed is False and zero.reason.startswith("Drawdown freeze"))
    assert m.get_state().drawdown_freeze_active is False

    buy = m.pre_trade_check(1.0, 90.0)
    assert not buy.allowed
    assert "Drawdown freeze" in buy.reason
    assert m.get_state().drawdown_freeze_active is True


def test_zero_pnl_sale_is_not_counted_as_a_win_or_a_loss() -> None:
    """Design: only a sale with pnl != 0 enters the win/loss statistics (risk_manager.py:438)."""
    m = _make_manager()
    m.record_trade_outcome(0.0, trade_type="sell")
    state = m.get_state()
    assert state.total_wins == 0
    assert state.total_losses == 0


def test_new_day_resets_daily_pnl_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _make_manager()
    m.record_trade_outcome(-3.0, trade_type="sell")
    assert m.get_state().daily_realized_pnl == pytest.approx(-3.0)
    monkeypatch.setattr(m, "_current_date", lambda: "2099-01-02")
    m._maybe_roll_day()
    assert m.get_state().daily_realized_pnl == 0.0


def test_liquidity_var_audit_line_uses_the_documented_formula(caplog: pytest.LogCaptureFixture, no_freeze) -> None:
    """spread 10% on $100: liquidity cost 0.5 * 0.10 * 100 = 5, VaR 10% of 100 = 10, LVaR = 15."""
    m = _make_manager()
    with caplog.at_level(logging.INFO):
        m.pre_trade_check(100.0, 1000.0, best_bid=90.0, best_ask=100.0)
    assert "LVaR=$15.00" in caplog.text


def test_kelly_average_win_and_loss_are_not_clamped_to_one_dollar() -> None:
    """Averages below $1 must stay as they are (the Kelly inputs for cheap skins)."""
    m = _make_manager()
    m.record_trade_outcome(0.5, trade_type="sell")
    assert m._avg_win_usd == pytest.approx(0.5)
    m.record_trade_outcome(-0.25, trade_type="sell")
    assert m._avg_loss_usd == pytest.approx(0.25)


def test_cold_start_values_are_zero() -> None:
    m = _make_manager()
    assert m._avg_win_usd == 0.0
    assert m._avg_loss_usd == 0.0
    assert m._last_proposed_size == 0.0
    assert m.get_state().peak_equity_usd == 0.0


def test_balance_reserve_is_subtracted_from_equity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Config, "DRAWDOWN_FREEZE_ENABLED", False)
    monkeypatch.setattr(Config, "BALANCE_RESERVE_USD", 5.0, raising=False)
    m = _make_manager()
    assert m.pre_trade_check(95.0, 100.0).allowed
    assert not m.pre_trade_check(96.0, 100.0).allowed


def test_max_drawdown_seen_keeps_the_deepest_drop(no_freeze) -> None:
    m = _make_manager(max_drawdown_pct=50.0, soft_halt_drawdown_pct=49.0, initial_equity_usd=100.0)
    m.pre_trade_check(0.0, 90.0)   # 10% drawdown
    m.pre_trade_check(0.0, 100.0)  # recovered
    assert m.get_state().max_drawdown_pct == pytest.approx(10.0)


def test_safe_mode_result_is_a_halt(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _make_manager()
    m._state_restore_failed = True
    result = m.pre_trade_check(1.0, 100.0)
    assert not result.allowed
    assert result.triggered_halt is True


def test_undo_of_a_zero_pnl_sale_changes_nothing() -> None:
    """A reverted sale with pnl 0 was never counted: undo must leave wins and losses alone."""
    m = _make_manager()
    m.record_trade_outcome(1.0, trade_type="sell")
    m.record_trade_outcome(-2.0, trade_type="sell")
    before = (m._total_wins, m._total_losses, m._avg_win_usd, m._avg_loss_usd)
    m.undo_sale_statistics(0.0)
    assert (m._total_wins, m._total_losses, m._avg_win_usd, m._avg_loss_usd) == before


def test_undo_keeps_a_sub_dollar_average_and_zero_when_empty() -> None:
    m = _make_manager()
    m.record_trade_outcome(1.0, trade_type="sell")
    m.record_trade_outcome(0.2, trade_type="sell")
    assert m._avg_win_usd == pytest.approx(0.6)
    m.undo_sale_statistics(1.0)  # leaves one win of 0.2
    assert m._total_wins == 1
    assert m._avg_win_usd == pytest.approx(0.2)
    m.undo_sale_statistics(0.2)  # no wins left
    assert m._total_wins == 0
    assert m._avg_win_usd == 0.0


def test_max_drawdown_seen_follows_a_slightly_deeper_drop(no_freeze) -> None:
    m = _make_manager(max_drawdown_pct=50.0, soft_halt_drawdown_pct=49.0, initial_equity_usd=100.0)
    m.pre_trade_check(0.0, 90.0)     # 10.00%
    m.pre_trade_check(0.0, 89.95)    # 10.05%
    assert m.get_state().max_drawdown_pct == pytest.approx(10.05, abs=1e-6)
