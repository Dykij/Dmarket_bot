"""fee_utils: real DMarket fee per title, 10% for everything not on the reduced-fee list."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.config import Config
from src.core.target_sniping import position_guard
from src.core.target_sniping.position_guard import _PositionGuardMixin
from src.core.target_sniping.ranking import rank_candidates_by_spread
from src.utils import clock, fee_utils
from src.utils.fee_schedule import parse_customized_fees
from src.utils.fee_utils import (
    get_sell_fee_rate,
    get_total_fee_rate,
    refresh_fee_schedule,
    sale_time_after_lock,
    set_fee_schedule,
)

NOW = 1_796_000_000.0
DAY = 86400
REDUCED = "AK-47 | Redline (Field-Tested)"


def _answer(expires_in: float = DAY, default: str = "0.1") -> dict:
    return {
        "defaultFee": {"minAmount": 1, "fraction": default},
        "reducedFees": [{
            "title": REDUCED, "fraction": "0.02", "minPrice": 100, "maxPrice": 5000,
            "expiresAt": int(NOW + expires_in),
        }],
    }


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now_ts", lambda: NOW)


def test_unknown_fee_is_ten_percent_whatever_config_says(monkeypatch) -> None:
    monkeypatch.setattr(Config, "FEE_RATE", 0.05)
    assert get_sell_fee_rate() == 0.10
    assert get_sell_fee_rate(REDUCED, 10.0) == 0.10  # list not loaded


@pytest.mark.parametrize(
    ("title", "price", "expected"),
    [
        (REDUCED, 10.0, 0.02),
        (REDUCED, 50.0, 0.02),   # maxPrice is inclusive
        (REDUCED, 50.01, 0.10),  # above the price range
        (REDUCED, 0.99, 0.10),   # below the price range
        ("Not listed", 10.0, 0.10),
    ],
)
def test_fee_by_title_and_price(title: str, price: float, expected: float) -> None:
    set_fee_schedule(parse_customized_fees(_answer()))
    assert get_sell_fee_rate(title, price) == pytest.approx(expected)


def test_reduced_fee_must_outlive_the_trade_lock(monkeypatch) -> None:
    set_fee_schedule(parse_customized_fees(_answer(expires_in=3 * DAY)))
    monkeypatch.setattr(Config, "TRADE_LOCK_HOURS", 0)
    assert get_sell_fee_rate(REDUCED, 10.0, sale_time_after_lock()) == pytest.approx(0.02)
    monkeypatch.setattr(Config, "TRADE_LOCK_HOURS", 168)
    assert get_sell_fee_rate(REDUCED, 10.0, sale_time_after_lock()) == pytest.approx(0.10)


def test_total_fee_adds_withdrawal(monkeypatch) -> None:
    monkeypatch.setattr(Config, "WITHDRAWAL_FEE_RATE", 0.01)
    assert get_total_fee_rate() == pytest.approx(0.11)


@pytest.mark.parametrize("bad", ["abc", None, "0", "1.5"])
def test_unreadable_reduced_entry_pays_default(bad) -> None:
    raw = _answer()
    raw["reducedFees"][0]["fraction"] = bad
    set_fee_schedule(parse_customized_fees(raw))
    assert get_sell_fee_rate(REDUCED, 10.0) == pytest.approx(0.10)


@pytest.mark.asyncio
async def test_refresh_loads_once_and_respects_the_interval(monkeypatch) -> None:
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _answer()
    await refresh_fee_schedule(client, "a8db")
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 1
    assert get_sell_fee_rate(REDUCED, 10.0) == pytest.approx(0.02)

    monkeypatch.setattr(clock, "now_ts", lambda: NOW + fee_utils._REFRESH_SECONDS)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [RuntimeError("503"), {}, {"defaultFee": {}, "reducedFees": []}])
async def test_failed_refresh_keeps_the_old_list_and_retries(monkeypatch, answer) -> None:
    set_fee_schedule(parse_customized_fees(_answer()))
    client = AsyncMock()
    client.get_customized_fees_all.side_effect = [answer, _answer(default="0.07")]
    await refresh_fee_schedule(client, "a8db")
    assert get_sell_fee_rate(REDUCED, 10.0) == pytest.approx(0.02)
    assert get_sell_fee_rate("Not listed", 10.0) == pytest.approx(0.10)

    monkeypatch.setattr(clock, "now_ts", lambda: NOW + fee_utils._RETRY_SECONDS)
    await refresh_fee_schedule(client, "a8db")
    assert get_sell_fee_rate("Not listed", 10.0) == pytest.approx(0.07)


@pytest.mark.usefixtures("no_trade_lock")
def test_ranking_uses_the_fee_of_each_title() -> None:
    """8% spread: profitable at 2%, a loss at 10%."""
    set_fee_schedule(parse_customized_fees(_answer()))
    agg = {
        t: {"best_bid": 10.8, "best_ask": 10.0, "ask_count": 5, "bid_count": 5}
        for t in (REDUCED, "Not listed")
    }
    ranked = rank_candidates_by_spread([{"title": t} for t in agg], agg)
    assert [title for title, _ in ranked] == [REDUCED]


@pytest.mark.asyncio
@pytest.mark.parametrize(("bid", "sold"), [(10.0, 0), (9.6, 0), (9.4, 1)])
async def test_stop_loss_ignores_the_fee_level(monkeypatch, bid: float, sold: int) -> None:
    """With a 10% fee inside the 10% threshold an unchanged price would dump the position."""
    monkeypatch.setattr(position_guard, "STOP_LOSS_PCT", 10.0)
    monkeypatch.setattr(position_guard, "STOP_LOSS_MIN_AGE_HOURS", 0)
    monkeypatch.setattr(position_guard, "STOP_LOSS_ENABLED", True)
    guard = _PositionGuardMixin()
    guard._get_current_price = AsyncMock(return_value=bid)
    guard._execute_liquidation = AsyncMock(side_effect=lambda items, *_: len(items))
    row = {"id": 1, "hash_name": "Not listed", "buy_price": 10.0, "acquired_at": NOW - DAY}
    with patch.object(position_guard, "_run_db", AsyncMock(return_value=[row])):
        assert await guard.check_stop_losses("a8db") == sold
