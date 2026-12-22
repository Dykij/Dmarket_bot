"""A risk state that cannot be read blocks buys and is not overwritten."""

from __future__ import annotations

import json

import pytest

from src.db.price_history import price_db
from src.risk.risk_manager import RiskManager

KEY = "risk_manager_state"


@pytest.fixture(autouse=True)
def _saved_state():
    before = price_db.get_state(KEY)
    yield
    price_db.save_state(KEY, before or "")


def _allowed(risk: RiskManager) -> bool:
    return risk.pre_trade_check(1.0, 43.0).allowed


def test_unreadable_state_blocks_buys_and_is_kept() -> None:
    price_db.save_state(KEY, "{broken")
    risk = RiskManager()
    assert not _allowed(risk)
    assert not _allowed(risk)  # the check itself must not leave the safe mode
    risk.save_state_to_db()
    assert price_db.get_state(KEY) == "{broken"
    assert not _allowed(risk)


def test_safe_mode_ends_when_the_state_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    price_db.save_state(KEY, json.dumps({"peak_equity": 44.0, "current_equity": 44.0, "total_wins": 7}))
    with monkeypatch.context() as m:
        m.setattr(price_db, "get_state", lambda *_: (_ for _ in ()).throw(OSError("locked")))
        risk = RiskManager()
        assert not _allowed(risk)
    risk.save_state_to_db()  # end of the cycle: reads the state again
    assert risk.get_state().total_wins == 7
    assert risk.get_state().peak_equity_usd == 44.0
    assert _allowed(risk)


def test_no_saved_state_is_not_an_error() -> None:
    price_db.save_state(KEY, "")
    assert _allowed(RiskManager())
