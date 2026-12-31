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


def _entry(title: str, fraction: str = "0.02", expires_in: float = DAY) -> dict:
    return {
        "title": title, "fraction": fraction, "minPrice": 0, "maxPrice": 5000, "expiresAt": int(NOW + expires_in),
    }


def _list(*entries: dict, default: str = "0.1", **extra: bool) -> dict:
    return {"defaultFee": {"minAmount": 1, "fraction": default}, "reducedFees": list(entries), **extra}


@pytest.mark.asyncio
async def test_partial_list_updates_the_old_one_and_keeps_its_live_entries(caplog) -> None:
    old = parse_customized_fees(_list(
        _entry("Kept"), _entry("Updated"), _entry("Expired", expires_in=0),
        _entry("Half expired", "0.03"), _entry("Half expired", "0.01", expires_in=-1),
    ))
    old_titles = {title: list(entries) for title, entries in old.reduced.items()}
    set_fee_schedule(old)
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _list(
        _entry("Updated", "0.05"), _entry("New"), default="0.07", complete=False
    )

    await refresh_fee_schedule(client, "a8db")

    now_used = fee_utils._schedule
    assert now_used is not None
    assert {title: [e.fraction for e in entries] for title, entries in now_used.reduced.items()} == {
        "Kept": [0.02], "Half expired": [0.03], "Updated": [0.05], "New": [0.02],
    }
    assert get_sell_fee_rate("Expired", 10.0) == pytest.approx(0.07)
    assert old.reduced == old_titles, "the old schedule is changed in place"
    warning = next(r.getMessage() for r in caplog.records if r.levelname == "WARNING")
    assert "partial" in warning
    assert "2 titles read, 2 kept" in warning


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("extra", "seconds"), [({"complete": False}, 600), ({"complete": True}, 6 * 3600), ({}, 6 * 3600)]
)
async def test_partial_list_is_read_again_sooner(monkeypatch, extra: dict, seconds: int) -> None:
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _list(_entry(REDUCED), **extra)
    await refresh_fee_schedule(client, "a8db")
    assert get_sell_fee_rate(REDUCED, 10.0) == pytest.approx(0.02)  # used even without an older list

    monkeypatch.setattr(clock, "now_ts", lambda: NOW + seconds - 1)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 1
    monkeypatch.setattr(clock, "now_ts", lambda: NOW + seconds)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{}, {"complete": True}])
async def test_whole_list_replaces_the_old_one(extra: dict) -> None:
    """The backtest client answers without `complete`."""
    set_fee_schedule(parse_customized_fees(_list(_entry("Old"))))
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _list(_entry("New"), **extra)
    await refresh_fee_schedule(client, "a8db")
    assert get_sell_fee_rate("New", 10.0) == pytest.approx(0.02)
    assert get_sell_fee_rate("Old", 10.0) == pytest.approx(0.10)


EMPTY_LISTS = [
    _list(default="0.07"),
    _list(default="0.07", complete=True),
    _list(_entry("Unreadable", "abc"), default="0.07", complete=True),
]


async def _assert_next_read(client: AsyncMock, monkeypatch, *, start_s: int, seconds: int) -> None:
    """The next read happens `seconds` after `start_s`, not a second earlier."""
    reads = client.get_customized_fees_all.await_count
    monkeypatch.setattr(clock, "now_ts", lambda: NOW + start_s + seconds - 1)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == reads
    monkeypatch.setattr(clock, "now_ts", lambda: NOW + start_s + seconds)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == reads + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", EMPTY_LISTS)
async def test_empty_list_ends_live_discounts_and_is_read_again_soon(monkeypatch, caplog, empty: dict) -> None:
    set_fee_schedule(parse_customized_fees(_list(_entry("Old"), _entry("Expired", expires_in=0))))
    client = AsyncMock()
    client.get_customized_fees_all.return_value = empty

    await refresh_fee_schedule(client, "a8db")

    assert get_sell_fee_rate("Old", 10.0) == pytest.approx(0.07)
    assert get_sell_fee_rate("Not listed", 10.0) == pytest.approx(0.07)
    (warning,) = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert "empty" in warning
    await _assert_next_read(client, monkeypatch, start_s=0, seconds=600)


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", EMPTY_LISTS)
async def test_second_empty_list_in_a_row_is_believed(monkeypatch, caplog, empty: dict) -> None:
    set_fee_schedule(parse_customized_fees(_list(_entry("Old"))))
    client = AsyncMock()
    client.get_customized_fees_all.return_value = empty

    await refresh_fee_schedule(client, "a8db")
    await _assert_next_read(client, monkeypatch, start_s=0, seconds=600)

    assert get_sell_fee_rate("Old", 10.0) == pytest.approx(0.07)
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1
    await _assert_next_read(client, monkeypatch, start_s=600, seconds=6 * 3600)


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", EMPTY_LISTS)
async def test_whole_list_after_an_empty_one_brings_the_discounts_back(monkeypatch, empty: dict) -> None:
    set_fee_schedule(parse_customized_fees(_list(_entry("Old"))))
    client = AsyncMock()
    client.get_customized_fees_all.side_effect = [empty, _list(_entry("Old")), _list(_entry("Old"))]

    await refresh_fee_schedule(client, "a8db")
    assert get_sell_fee_rate("Old", 10.0) == pytest.approx(0.07)
    await _assert_next_read(client, monkeypatch, start_s=0, seconds=600)

    assert get_sell_fee_rate("Old", 10.0) == pytest.approx(0.02)
    await _assert_next_read(client, monkeypatch, start_s=600, seconds=6 * 3600)


@pytest.mark.asyncio
async def test_repeated_merges_do_not_extend_old_entries(monkeypatch) -> None:
    set_fee_schedule(parse_customized_fees(_list(_entry("Kept", expires_in=3600))))
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _list(default="0.07", complete=False)
    rates = {}
    for passed_s in (0, 600, 1200, 1800, 2400, 3000, 3599, 3600):
        monkeypatch.setattr(clock, "now_ts", lambda now=NOW + passed_s: now)
        await refresh_fee_schedule(client, "a8db")
        rates[passed_s] = get_sell_fee_rate("Kept", 10.0)

    assert client.get_customized_fees_all.await_count == 7
    assert rates[3599] == pytest.approx(0.02)
    assert rates[3600] == pytest.approx(0.07)


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{}, {"complete": True}])
@pytest.mark.parametrize("old", [None, _list(_entry("Expired", expires_in=0))])
async def test_empty_list_is_accepted_when_nothing_live_is_known(monkeypatch, extra: dict, old: dict | None) -> None:
    set_fee_schedule(parse_customized_fees(old) if old else None)
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _list(default="0.07", **extra)

    await refresh_fee_schedule(client, "a8db")

    assert fee_utils._schedule is not None
    assert fee_utils._schedule.reduced == {}
    assert get_sell_fee_rate("Expired", 10.0) == pytest.approx(0.07)
    monkeypatch.setattr(clock, "now_ts", lambda: NOW + 6 * 3600 - 1)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 1
    monkeypatch.setattr(clock, "now_ts", lambda: NOW + 6 * 3600)
    await refresh_fee_schedule(client, "a8db")
    assert client.get_customized_fees_all.await_count == 2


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


@pytest.mark.asyncio
async def test_whole_list_over_live_discounts_is_read_again_in_six_hours(monkeypatch) -> None:
    """Only an empty list is suspicious; an ordinary one must not be read every ten minutes."""
    set_fee_schedule(parse_customized_fees(_list(_entry("Old"))))
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _list(_entry("New"), complete=True)

    await refresh_fee_schedule(client, "a8db")

    await _assert_next_read(client, monkeypatch, start_s=0, seconds=6 * 3600)


@pytest.mark.asyncio
async def test_empty_list_is_doubted_when_a_later_entry_of_a_title_is_live(monkeypatch) -> None:
    set_fee_schedule(parse_customized_fees(_list(_entry("Old", expires_in=0), _entry("Old", "0.03"))))
    client = AsyncMock()
    client.get_customized_fees_all.return_value = _list(complete=True)

    await refresh_fee_schedule(client, "a8db")

    await _assert_next_read(client, monkeypatch, start_s=0, seconds=600)
