"""Sell paths of position_guard._execute_liquidation: side of the price, fee, partial and failed sales.

Dry-run branch: no network. Live branch: the API client is a stub that raises or answers.
These tests pin the current behaviour; they do not change it.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client.exceptions import DMarketResponseError
from src.config import Config
from src.core.target_sniping import position_guard as pg
from src.core.target_sniping.position_guard import _PositionGuardMixin

FEE = 0.10


class Guard(_PositionGuardMixin):
    def __init__(self, bid: float, ask: float) -> None:
        self.client = AsyncMock()
        self._current_agg_prices = {"AK": {"best_bid": bid, "best_ask": ask}}
        self._background_tasks: set = set()
        self._last_liquidated_ids: set = set()


def _row(row_id: int = 1, buy: float = 10.0, dm: str = "dm-1") -> dict[str, Any]:
    return {"id": row_id, "hash_name": "AK", "buy_price": buy, "dm_item_id": dm}


@pytest.fixture
def db_calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    """Record DB writes instead of touching SQLite."""
    calls: dict[str, list] = {"run": [], "notify": []}

    async def fake_run_db(db, fn, *args, **kwargs):
        calls["run"].append((getattr(fn, "_mock_name", None) or getattr(fn, "__name__", str(fn)), args))
        return None

    monkeypatch.setattr(pg, "_get_price_db", lambda: MagicMock())
    monkeypatch.setattr(pg, "_run_db", fake_run_db)
    monkeypatch.setattr(
        _PositionGuardMixin,
        "_spawn_sell_notification",
        staticmethod(lambda *a, **k: calls["notify"].append((a, k))),
    )
    monkeypatch.setattr(pg, "get_total_fee_rate", lambda *a, **k: FEE)
    monkeypatch.setattr(Config, "DRY_RUN", True)
    return calls


def _names(calls: dict) -> list[str]:
    return [name for name, _ in calls["run"]]


@pytest.mark.asyncio
async def test_stop_loss_above_the_bid_becomes_an_offer_not_a_sale(db_calls) -> None:
    guard = Guard(bid=9.0, ask=10.0)  # ask is above the sell price: only the bid decides
    done = await guard._execute_liquidation([(_row(), 9.5, "loss")], "a8db", "STOP-LOSS")
    assert done == 1
    assert "update_virtual_status" not in _names(db_calls)
    assert "record_virtual_sale" not in _names(db_calls)
    assert "mark_listed" in _names(db_calls), "an offer must be remembered for the sale check"


@pytest.mark.asyncio
async def test_stop_loss_at_or_below_the_bid_is_sold_with_fee(db_calls) -> None:
    guard = Guard(bid=9.0, ask=10.0)
    done = await guard._execute_liquidation([(_row(), 9.0, "loss")], "a8db", "STOP-LOSS")
    assert done == 1
    sale = [args for name, args in db_calls["run"] if name == "record_virtual_sale"]
    assert sale, "a sale at the bid must be recorded"
    sold_id, price, fee = sale[0]
    assert price == pytest.approx(9.0)
    assert fee == pytest.approx(round(9.0 * FEE, 4)), "fee is price times the rate, not divided"


@pytest.mark.asyncio
async def test_take_profit_is_sold_even_above_the_bid(db_calls) -> None:
    guard = Guard(bid=9.0, ask=10.0)
    done = await guard._execute_liquidation([(_row(), 9.5, "tp")], "a8db", "TAKE-PROFIT")
    assert done == 1
    assert "record_virtual_sale" in _names(db_calls)


@pytest.mark.asyncio
async def test_notification_profit_is_price_minus_buy_minus_fee(db_calls) -> None:
    guard = Guard(bid=9.0, ask=10.0)
    await guard._execute_liquidation([(_row(buy=10.0), 9.0, "loss")], "a8db", "STOP-LOSS")
    (args, _kwargs) = db_calls["notify"][0]
    name, buy, sell, profit = args[:4]
    assert (buy, sell) == (10.0, 9.0)
    assert profit == pytest.approx(9.0 - 10.0 - round(9.0 * FEE, 4))


@pytest.mark.asyncio
async def test_row_without_an_asset_id_is_skipped(db_calls) -> None:
    guard = Guard(bid=9.0, ask=10.0)
    row = _row(dm="")
    row.pop("dm_item_id")
    assert await guard._execute_liquidation([(row, 9.0, "x")], "a8db", "STOP-LOSS") == 0
    assert db_calls["run"] == []


@pytest.mark.asyncio
async def test_live_timeout_is_not_retried_and_counts_nothing(db_calls, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    guard = Guard(bid=9.0, ask=10.0)
    guard.client.batch_create_offers_v2 = AsyncMock(side_effect=asyncio.TimeoutError())
    done = await guard._execute_liquidation([(_row(), 9.0, "loss")], "a8db", "STOP-LOSS")
    assert done == 0
    assert guard.client.batch_create_offers_v2.await_count == 1, "unknown outcome: no second try"
    assert db_calls["run"] == []


@pytest.mark.asyncio
async def test_live_definite_rejection_falls_back_to_single_offers(db_calls, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    guard = Guard(bid=9.0, ask=10.0)
    rejected = DMarketResponseError(request_info=MagicMock(), history=(), status=400)
    single_ok = {"offers": [{"assetId": "dm-1", "id": "off-1"}]}
    guard.client.batch_create_offers_v2 = AsyncMock(side_effect=[rejected, single_ok])
    done = await guard._execute_liquidation([(_row(), 9.0, "loss")], "a8db", "STOP-LOSS")
    assert done == 1
    assert guard.client.batch_create_offers_v2.await_count == 2


@pytest.mark.asyncio
async def test_partial_batch_counts_only_the_offers_that_exist(db_calls, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    guard = Guard(bid=9.0, ask=10.0)
    answer = {
        "offers": [{"assetId": "dm-1", "id": "off-1"}],
        "failed": [{"assetId": "dm-2", "code": "X", "reasonCode": "R"}],
    }
    guard.client.batch_create_offers_v2 = AsyncMock(return_value=answer)
    items = [(_row(1, dm="dm-1"), 9.0, "a"), (_row(2, dm="dm-2"), 9.0, "b")]
    done = await guard._execute_liquidation(items, "a8db", "STOP-LOSS")
    assert done == 1
    assert guard._last_liquidated_ids == {1}


@pytest.mark.asyncio
async def test_live_offer_notification_profit_uses_price_times_fee(db_calls, monkeypatch) -> None:
    """Live branch (batch answered): the fee in the notification is price times the rate."""
    monkeypatch.setattr(Config, "DRY_RUN", False)
    guard = Guard(bid=9.0, ask=10.0)
    guard.client.batch_create_offers_v2 = AsyncMock(
        return_value={"offers": [{"assetId": "dm-1", "id": "off-1"}]}
    )
    done = await guard._execute_liquidation([(_row(buy=10.0), 9.0, "loss")], "a8db", "STOP-LOSS")
    assert done == 1
    (args, _kwargs) = db_calls["notify"][0]
    profit = args[3]
    assert profit == pytest.approx(9.0 - 10.0 - round(9.0 * FEE, 4))


@pytest.mark.asyncio
async def test_live_single_fallback_profit_uses_price_times_fee(db_calls, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DRY_RUN", False)
    guard = Guard(bid=9.0, ask=10.0)
    rejected = DMarketResponseError(request_info=MagicMock(), history=(), status=400)
    guard.client.batch_create_offers_v2 = AsyncMock(
        side_effect=[rejected, {"offers": [{"assetId": "dm-1", "id": "off-1"}]}]
    )
    done = await guard._execute_liquidation([(_row(buy=10.0), 9.0, "loss")], "a8db", "STOP-LOSS")
    assert done == 1
    (args, _kwargs) = db_calls["notify"][0]
    assert args[3] == pytest.approx(9.0 - 10.0 - round(9.0 * FEE, 4))


@pytest.mark.asyncio
async def test_stop_loss_price_is_built_from_the_bid_and_the_ask(db_calls, monkeypatch) -> None:
    """check_stop_losses prices the offer with _stop_price(bid, ask): the bid and ask must not swap."""
    monkeypatch.setattr(pg, "STOP_LOSS_ENABLED", True)
    monkeypatch.setattr(pg, "STOP_LOSS_PCT", 10.0)
    monkeypatch.setattr(pg, "STOP_LOSS_FEE_ALLOWANCE_PCT", 5.0)
    monkeypatch.setattr(pg, "STOP_LOSS_MIN_AGE_HOURS", 0.0)
    import time

    guard = Guard(bid=8.5, ask=9.0)
    row = _row(buy=10.0)
    row["acquired_at"] = time.time() - 48 * 3600
    monkeypatch.setattr(pg, "_run_db", AsyncMock(return_value=[row]))
    guard._execute_liquidation = AsyncMock(return_value=1)
    assert await guard.check_stop_losses("a8db") == 1
    items = guard._execute_liquidation.call_args.args[0]
    sell_price = items[0][1]
    assert sell_price == pytest.approx(pg._stop_price("AK", 10.0, 8.5, 9.0))
