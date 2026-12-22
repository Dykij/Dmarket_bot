"""Stop-loss trigger boundaries (position_guard._stop_loss_hit), from the mutation survivors.

The trigger is trading behaviour: these tests pin the current rule and do not change it.
Rule: loss_pct + FEE_ALLOWANCE >= STOP_LOSS_PCT. With the 10% stop and the 5% allowance it fires
at a 5% drop, the value in the position_guard comment.
"""

from __future__ import annotations

import pytest

from src.core.target_sniping import position_guard as pg


@pytest.fixture
def stop_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pg, "STOP_LOSS_ENABLED", True)
    monkeypatch.setattr(pg, "STOP_LOSS_PCT", 10.0)
    monkeypatch.setattr(pg, "STOP_LOSS_FEE_ALLOWANCE_PCT", 5.0)


def test_fires_exactly_at_a_five_percent_drop(stop_loss) -> None:
    assert pg._stop_loss_hit(10.0, 9.5) is True  # loss 5.0 + 5.0 == 10.0


def test_does_not_fire_just_above_the_boundary(stop_loss) -> None:
    assert pg._stop_loss_hit(10.0, 9.51) is False  # loss 4.9 + 5.0 < 10.0


def test_allowance_is_added_not_subtracted(stop_loss) -> None:
    # With subtraction a 15% drop would be needed; the rule above fires at 5%.
    assert pg._stop_loss_hit(10.0, 9.4) is True


@pytest.mark.parametrize(("buy", "ask"), [(0.0, 9.0), (-1.0, 9.0), (10.0, 0.0), (10.0, -1.0)])
def test_no_trigger_without_a_valid_buy_price_or_ask(stop_loss, buy: float, ask: float) -> None:
    assert pg._stop_loss_hit(buy, ask) is False


def test_disabled_stop_loss_never_fires(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pg, "STOP_LOSS_ENABLED", False)
    assert pg._stop_loss_hit(10.0, 1.0) is False
