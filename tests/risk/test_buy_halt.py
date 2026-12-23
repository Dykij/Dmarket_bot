"""buy_halt() tells the owner what pre_trade_check does, and the finished day survives the reset."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from src.config import Config
from src.db.price_history import price_db
from src.risk.risk_manager import RiskManager
from tests.risk._risk_helpers import _make_manager


def _lose(times: int, usd: float) -> Callable[[RiskManager], None]:
    def act(rm: RiskManager) -> None:
        for _ in range(times):
            rm.record_trade_outcome(pnl_usd=-usd, trade_type="sell")
    return act


def _drawdown(pct: float) -> Callable[[RiskManager], None]:
    return lambda rm: rm._update_equity(100.0 - pct)


def _unreadable(rm: RiskManager) -> None:
    rm._state_restore_failed = True


@pytest.mark.parametrize(
    ("freeze", "act", "kind"),
    [
        (True, lambda rm: None, None),
        (True, _drawdown(4.9), None),
        (True, _lose(2, 1.0), None),
        (True, _unreadable, "safe_mode"),
        (True, lambda rm: [rm.record_trade_outcome(0.0) for _ in range(5)], "trade_count"),
        (True, _lose(1, 10.0), "daily_loss"),
        (True, _lose(3, 1.0), "loss_streak"),
        (True, _drawdown(12.0), "drawdown_freeze"),
        (False, _drawdown(12.0), "soft_halt"),
        (False, _drawdown(15.0), "max_drawdown"),
        (True, _drawdown(5.0), "soft_halt"),
    ],
)
def test_same_answer_as_the_gate(
    monkeypatch: pytest.MonkeyPatch, freeze: bool, act: Callable[[RiskManager], None], kind: str | None
) -> None:
    monkeypatch.setattr(Config, "DRAWDOWN_FREEZE_ENABLED", freeze)
    monkeypatch.setattr(Config, "DRAWDOWN_FREEZE_THRESHOLD", 0.10)
    rm = _make_manager(daily_trade_limit=5, initial_equity_usd=100.0)
    act(rm)
    halt = rm.buy_halt()
    assert (halt.kind if halt else None) == kind
    check = rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=rm.get_state().current_equity_usd)
    assert check.allowed is (halt is None), check.reason


def test_halt_ends_without_a_new_check() -> None:
    """The soft_halt_active flag stays up until an item passes the gate; buy_halt must not."""
    rm = _make_manager(initial_equity_usd=100.0)
    rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=94.0)
    rm._update_equity(99.0)
    assert rm.get_state().soft_halt_active is True
    assert rm.buy_halt() is None


def test_finished_day_is_kept_with_all_its_halts(monkeypatch: pytest.MonkeyPatch) -> None:
    rm = _make_manager(daily_loss_limit=5.0, initial_equity_usd=100.0)
    rm._today = "2026-12-22"
    monkeypatch.setattr(rm, "_current_date", lambda: "2026-12-22")
    rm._update_equity(94.0)
    assert rm.buy_halt() is not None  # drawdown 6%, it ends during the day
    rm._update_equity(100.0)
    rm.record_trade_outcome(pnl_usd=-6.0, trade_type="sell")  # nobody asks about this one before midnight
    monkeypatch.setattr(rm, "_current_date", lambda: "2026-12-23")

    assert rm.get_state().daily_realized_pnl == 0.0
    assert rm.buy_halt() is None
    day = rm.previous_day
    assert day is not None
    assert (day.date, day.realized_pnl, day.trade_count) == ("2026-12-22", -6.0, 1)
    assert len(day.halts) == 2
    assert "просадка 6.0%" in day.halts[0]
    assert "убыток за день $6.00" in day.halts[1]


def test_halts_of_the_day_survive_a_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    saved: dict[str, str] = {}
    monkeypatch.setattr(price_db, "get_state", saved.get)
    monkeypatch.setattr(price_db, "save_state", saved.__setitem__)
    rm = _make_manager(initial_equity_usd=100.0)
    rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=94.0)
    rm.buy_halt()
    rm._update_equity(100.0)
    rm.save_state_to_db()

    restarted = _make_manager()
    assert restarted.buy_halt() is None
    monkeypatch.setattr(restarted, "_current_date", lambda: "2999-01-01")
    restarted.get_state()
    day = restarted.previous_day
    assert day is not None
    assert day.blocked_count == 1
    assert day.halts == ("просадка 6.0% при пороге 5.0%",)


def test_safe_mode_stays_in_the_day_after_a_repeated_read(monkeypatch: pytest.MonkeyPatch) -> None:
    saved: dict[str, str] = {}
    monkeypatch.setattr(price_db, "save_state", saved.__setitem__)
    before = _make_manager(initial_equity_usd=100.0)
    before.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=94.0)
    before.buy_halt()
    before._update_equity(100.0)
    before.save_state_to_db()

    def locked(key: str) -> str:
        raise OSError("database is locked")

    monkeypatch.setattr(price_db, "get_state", locked)
    rm = _make_manager()
    rm.pre_trade_check(proposed_size_usd=1.0, current_equity_usd=100.0)
    halt = rm.buy_halt()
    assert halt is not None
    assert halt.kind == "safe_mode"
    monkeypatch.setattr(price_db, "get_state", saved.get)
    rm.save_state_to_db()  # reads again instead of saving
    assert rm.buy_halt() is None
    assert set(rm._halts_today) == {"soft_halt", "safe_mode"}
    assert rm._daily_blocked == 2
