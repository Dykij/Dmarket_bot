"""Risk state: outcomes, briefing, day rollover, equity, fatal errors."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.risk.fatal_errors import (  # noqa: E402
    AuthError,
    ConfigError,
    DatabaseCorruption,
    LogicBug,
    classify,
    exit_code_for,
    is_fatal,
)
from src.risk.risk_manager import (  # noqa: E402
    RiskState,
)
from tests.risk._risk_helpers import _make_manager

# =====================================================================
# TestRecordTradeOutcome
# =====================================================================

class TestRecordTradeOutcome:
    def test_buy_increments_count(self) -> None:
        rm = _make_manager()
        rm.record_trade_outcome(pnl_usd=-2.0, trade_type="buy", item_title="AK-47")
        assert rm.get_state().daily_trade_count == 1
        assert rm.get_state().daily_loss_usd == 0.0

    def test_sell_increments_count_and_pnl(self) -> None:
        rm = _make_manager()
        rm.record_trade_outcome(pnl_usd=+5.0, trade_type="sell", item_title="AK-47")
        assert rm.get_state().daily_trade_count == 1
        # daily_loss_usd is min(0, pnl) → 0 when pnl is positive
        assert rm.get_state().daily_loss_usd == 0.0

    def test_trades_today_log(self) -> None:
        rm = _make_manager()
        rm.record_trade_outcome(pnl_usd=-1.0, trade_type="sell", item_title="AK-47")
        rm.record_trade_outcome(pnl_usd=+3.0, trade_type="sell", item_title="AWP")
        # We don't expose _trades_today directly, but we can verify
        # get_state() reports the totals correctly.
        s = rm.get_state()
        assert s.daily_trade_count == 2

    def test_pnl_accumulates(self) -> None:
        rm = _make_manager()
        for pnl in [-1.0, -2.0, -3.0]:
            rm.record_trade_outcome(pnl_usd=pnl, trade_type="sell")
        assert rm.get_state().daily_loss_usd == -6.0


# =====================================================================
# TestGetState
# =====================================================================

class TestGetState:
    def test_state_dataclass_fields(self) -> None:
        s = RiskState()
        assert s.daily_loss_usd == 0.0
        assert s.daily_loss_limit_usd == 0.0
        assert s.daily_trade_count == 0
        assert s.daily_trade_limit == 0
        assert s.max_drawdown_pct == 0.0
        assert s.current_drawdown_pct == 0.0
        assert s.soft_halt_active is False
        assert s.daily_halt_active is False
        assert s.peak_equity_usd == 0.0
        assert s.current_equity_usd == 0.0
        assert s.last_reset_date == ""
        assert s.blocked_count_today == 0
        assert s.passed_count_today == 0

    def test_state_consistency_after_activity(self) -> None:
        rm = _make_manager(initial_equity_usd=100.0, soft_halt_drawdown_pct=20.0)
        rm.record_trade_outcome(pnl_usd=-5.0, trade_type="sell")
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=92.0)
        s = rm.get_state()
        assert s.daily_trade_count == 1
        assert s.passed_count_today == 1
        assert s.blocked_count_today == 0
        assert s.peak_equity_usd == 100.0
        assert s.current_drawdown_pct == pytest.approx(8.0, rel=1e-6)
        assert s.max_drawdown_pct == pytest.approx(8.0, rel=1e-6)


# =====================================================================
# TestGetDailyBriefingLines
# =====================================================================

class TestGetDailyBriefingLines:
    def test_returns_base_4_lines(self) -> None:
        rm = _make_manager()
        lines = rm.get_daily_briefing_lines()
        assert len(lines) >= 4
        assert any("Daily Risk Report" in line for line in lines)
        assert any("Realized PnL" in line for line in lines)
        assert any("Trades:" in line for line in lines)
        assert any("Max drawdown:" in line for line in lines)

    def test_soft_halt_warning_appended(self) -> None:
        rm = _make_manager(
            soft_halt_drawdown_pct=5.0,
            initial_equity_usd=100.0,
        )
        rm.pre_trade_check(proposed_size_usd=5.0, current_equity_usd=90.0)  # 10% DD
        lines = rm.get_daily_briefing_lines()
        assert any("Soft-halt" in line for line in lines)

    def test_daily_halt_warning_appended(self) -> None:
        rm = _make_manager(daily_loss_limit=5.0)
        rm.record_trade_outcome(pnl_usd=-5.0, trade_type="sell")
        lines = rm.get_daily_briefing_lines()
        assert any("Daily loss limit hit" in line for line in lines)

    def test_pump_summary_appended_when_blacklist_nonempty(self) -> None:
        det = MagicMock()
        det.stats.return_value = {"active_blacklist_size": 3, "total_detections": 5}
        rm = _make_manager(pump_detector=det)
        lines = rm.get_daily_briefing_lines()
        assert any("Pump-blacklist: 3" in line for line in lines)

    def test_pump_summary_omitted_when_blacklist_empty(self) -> None:
        det = MagicMock()
        det.stats.return_value = {"active_blacklist_size": 0, "total_detections": 0}
        rm = _make_manager(pump_detector=det)
        lines = rm.get_daily_briefing_lines()
        assert not any("Pump-blacklist" in line for line in lines)


# =====================================================================
# TestDayRollover
# =====================================================================

class TestDayRollover:
    def test_rollover_resets_counters(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rm = _make_manager(daily_trade_limit=10, daily_loss_limit=10.0)
        rm.record_trade_outcome(pnl_usd=-5.0, trade_type="sell")
        rm.record_trade_outcome(pnl_usd=-2.0, trade_type="sell")
        assert rm._daily_trade_count == 2
        assert rm._daily_realized_pnl == -7.0

        # Simulate day rollover: force _today to a past date
        rm._today = "2000-01-01"
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=50.0)

        # Counters must be reset
        s = rm.get_state()
        assert s.daily_trade_count == 0
        assert s.daily_loss_usd == 0.0
        assert s.blocked_count_today == 0
        assert s.passed_count_today == 1  # this call passed

    def test_rollover_preserves_peak_equity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Peak equity should NOT reset on day rollover (it's long-term)."""
        rm = _make_manager(initial_equity_usd=100.0)
        # First call sets peak to 110
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=110.0)
        assert rm.get_state().peak_equity_usd == 110.0

        # Rollover
        rm._today = "2000-01-01"
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=105.0)
        # Peak should still be 110
        assert rm.get_state().peak_equity_usd == 110.0

    def test_no_rollover_when_same_day(self) -> None:
        rm = _make_manager()
        rm.record_trade_outcome(pnl_usd=-5.0, trade_type="sell")
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=50.0)
        # Counters NOT reset (same day)
        s = rm.get_state()
        assert s.daily_trade_count == 1
        assert s.daily_loss_usd == -5.0


# =====================================================================
# TestUpdateEquity
# =====================================================================

class TestUpdateEquity:
    def test_peak_only_increases(self) -> None:
        rm = _make_manager(initial_equity_usd=100.0)
        # Equity goes 100 → 110 → 105 → 100 → 120
        # Peak should be 120
        for eq in [110, 105, 100, 120]:
            rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=eq)
        assert rm.get_state().peak_equity_usd == 120

    def test_drawdown_pct_correct(self) -> None:
        rm = _make_manager(initial_equity_usd=100.0)
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=80.0)
        s = rm.get_state()
        # 100 → 80 = 20% DD
        assert s.current_drawdown_pct == pytest.approx(20.0, rel=1e-6)

    def test_max_drawdown_seen_latches_high_watermark(self) -> None:
        rm = _make_manager(initial_equity_usd=100.0)
        # 20% DD then recover then 5% DD
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=80.0)
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=100.0)  # recover
        rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=95.0)  # 5% DD
        s = rm.get_state()
        assert s.max_drawdown_pct == pytest.approx(20.0, rel=1e-6)  # latched
        assert s.current_drawdown_pct == pytest.approx(5.0, rel=1e-6)


# =====================================================================
# TestFatalErrorClassification (cross-module sanity)
# =====================================================================

class TestFatalErrorClassification:
    """
    Sanity tests for fatal_errors.py — the watchdog uses these
    exit codes to decide whether to restart. If classification
    changes, our restart behaviour silently changes.
    """

    def test_config_error_is_fatal(self) -> None:
        assert is_fatal(ConfigError("bad config")) is True
        assert exit_code_for(ConfigError("x")) == 2

    def test_auth_error_is_fatal(self) -> None:
        assert is_fatal(AuthError("bad key")) is True
        assert exit_code_for(AuthError("x")) == 3

    def test_database_corruption_is_fatal(self) -> None:
        assert is_fatal(DatabaseCorruption("corrupt")) is True
        assert exit_code_for(DatabaseCorruption("x")) == 4

    def test_logic_bug_is_fatal(self) -> None:
        assert is_fatal(LogicBug("bug")) is True
        assert exit_code_for(LogicBug("x")) == 5

    def test_key_error_is_treated_as_logic_bug(self) -> None:
        """A KeyError in our code is almost always a bug. Treat as fatal."""
        assert is_fatal(KeyError("missing")) is True
        assert exit_code_for(KeyError("missing")) == 5

    def test_attribute_error_is_treated_as_logic_bug(self) -> None:
        assert is_fatal(AttributeError("missing")) is True
        assert exit_code_for(AttributeError("missing")) == 5

    def test_timeout_is_transient(self) -> None:
        """Network timeouts are NOT fatal — retry next cycle."""
        assert is_fatal(TimeoutError("net blip")) is False
        assert classify(TimeoutError()) == "TRANSIENT"

    def test_connection_error_is_transient(self) -> None:
        assert is_fatal(ConnectionError("net blip")) is False
        assert classify(ConnectionError()) == "TRANSIENT"

    def test_unknown_exception_is_fatal(self) -> None:
        """When in doubt, halt. Safer than a tight crash loop."""
        assert is_fatal(ValueError("weird")) is True
        assert classify(ValueError("weird")) == "UNKNOWN"
        assert exit_code_for(ValueError("weird")) == 6
