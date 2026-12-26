"""The owner is told when the bot does not know something: the buy time of an item, or
whether DMarket created the offers of an emergency liquidation."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.api.dmarket_api_client.exceptions import DMarketResponseError
from src.config import Config
from src.core.target_sniping import position_guard as pg
from src.core.target_sniping.position_guard import _PositionGuardMixin
from src.db.price_history.core import PriceHistoryDB
from src.telegram.control_bot.callback_data import ConfirmCallback
from src.utils import clock
from tests.unit.test_telegram_handlers import _state_module, chat  # noqa: F401

NOW = 1_800_000_000.0
DAY = 86400.0


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db = PriceHistoryDB(state_db=str(tmp_path / "s.db"), history_db=str(tmp_path / "h.db"))
    notifier = MagicMock(custom=AsyncMock(), listed=AsyncMock(), sell=AsyncMock())
    monkeypatch.setattr(pg, "price_db", db)
    monkeypatch.setattr(pg, "_get_notifier", lambda: notifier)
    monkeypatch.setattr(clock, "now_ts", lambda: NOW)
    monkeypatch.setattr(Config, "DRY_RUN", False)
    yield SimpleNamespace(db=db, notifier=notifier)
    db.close()


def _add(db: PriceHistoryDB, name: str, acquired: float = NOW - 8 * DAY, exclusive: int = 0) -> None:
    db.execute_and_get_lastrowid(
        "INSERT INTO virtual_inventory (hash_name, buy_price, status, acquired_at, unlock_at, "
        "dm_item_id, exclusive) VALUES (?, 10.0, 'idle', ?, ?, ?, ?)",
        (name, acquired, NOW - DAY, f"dm-{name}", exclusive),
    )


def _guard(**answer) -> _PositionGuardMixin:
    guard = _PositionGuardMixin()
    guard.client = AsyncMock()
    guard.client.batch_create_offers_v2 = AsyncMock(**answer)
    guard.client.get_aggregated_prices.return_value = {
        n: {"best_bid": 9.0, "best_ask": 9.5} for n in "ABC"}
    guard._current_agg_prices = {n: {"best_bid": 6.9, "best_ask": 7.0} for n in "ABC"}
    return guard


def _http(status: int) -> DMarketResponseError:
    return DMarketResponseError(MagicMock(), (), status=status)


# ---- the buy time is unknown -----------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("acquired", [0.0, -5.0, NOW + 2 * 3600])
async def test_wrong_buy_time_is_reported_once_and_nothing_is_sold(env, acquired: float) -> None:
    _add(env.db, "A", acquired)
    guard = _guard()
    for _ in range(3):
        assert await guard.check_stop_losses("a8db") == 0
    await asyncio.sleep(0)
    env.notifier.custom.assert_awaited_once()
    assert "A" in env.notifier.custom.await_args.args[0]
    guard.client.batch_create_offers_v2.assert_not_awaited()


@pytest.mark.asyncio
async def test_known_buy_time_and_keep_forever_items_are_not_reported(env) -> None:
    _add(env.db, "A", NOW - 3600)
    _add(env.db, "B", NOW + 60)  # a small clock difference is not an error
    _add(env.db, "C", 0.0, exclusive=1)
    await _guard().check_stop_losses("a8db")
    await asyncio.sleep(0)
    env.notifier.custom.assert_not_awaited()


# ---- emergency liquidation -------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("error", [asyncio.TimeoutError(), _http(503), _http(500), _http(429)])
async def test_lost_answer_is_unknown_not_an_error(env, error) -> None:
    for name in "ABC":
        _add(env.db, name)
    result = await _guard(side_effect=error).emergency_liquidate_all("a8db")
    assert (result["liquidated"], result["errors"]) == (0, 0)
    assert sorted(result["unknown"]) == ["A", "B", "C"]


@pytest.mark.asyncio
async def test_refused_and_unmentioned_items_are_told_apart(env) -> None:
    for name in "ABC":
        _add(env.db, name)
    answer = {"offers": [{"assetId": "dm-A", "id": "o1"}], "failed": [{"assetId": "dm-B", "code": "x"}]}
    result = await _guard(return_value=answer).emergency_liquidate_all("a8db")
    assert (result["liquidated"], result["total_value"], result["errors"]) == (1, 9.0, 1)
    assert result["unknown"] == ["C"]


@pytest.mark.asyncio
async def test_lost_answer_in_the_one_by_one_fallback(env) -> None:
    for name in "ABC":
        _add(env.db, name)
    answers = [_http(400), {"offers": [{"assetId": "dm-A", "id": "o1"}]}, _http(400), asyncio.TimeoutError()]
    result = await _guard(side_effect=answers).emergency_liquidate_all("a8db")
    assert (result["liquidated"], result["errors"], result["unknown"]) == (1, 1, ["C"])


@pytest.mark.asyncio
@pytest.mark.parametrize("unknown", [[], ["AK_47 | `Red*line`"], [f"Item {i}" for i in range(300)]])
async def test_telegram_report(chat, monkeypatch, unknown: list[str]) -> None:  # noqa: F811
    monkeypatch.setattr(_PositionGuardMixin, "emergency_liquidate_all", AsyncMock(return_value={
        "liquidated": 1, "total_value": 9.0, "errors": 0, "skipped_no_price": 0,
        "exclusive": 0, "unknown": unknown}))
    monkeypatch.setattr(_state_module().state, "client", AsyncMock())
    text = (await chat.press(ConfirmCallback(action="yes", context="liquidate").pack()))[-1]
    assert "Complete" not in text
    assert "$9.00" in text and "до комиссии" in text
    assert ("Исход неизвестен" in text) is bool(unknown)
    assert len(text) < 4096
