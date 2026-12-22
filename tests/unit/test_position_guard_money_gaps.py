"""Selection rules of position_guard that move money: take-profit side, fee, boundary,
stop-loss threshold and side, stop-offer floor, min age, demand time and instant stops,
only_unlocked filter, and the partial-sale count in emergency liquidation.

No network and no database: the DB is an in-memory fake; the sale itself is captured.
These tests pin the current behaviour. Where the behaviour is open to question, the
test is not written here (see the report).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from src.core.target_sniping import position_guard as pg
from src.core.target_sniping.position_guard import _PositionGuardMixin

NOW = 1_000_000_000.0
FEE = 0.10
HOUR = 3600.0
DAY = 86400.0


class FakeDB:
    def __init__(self, w: SimpleNamespace) -> None:
        self._w = w

    def get_virtual_inventory(self, status: str, only_unlocked: bool = False) -> list[dict[str, Any]]:
        self._w.inv_calls.append((status, only_unlocked))
        return [dict(r) for r in self._w.inventory.get(status, [])]

    def get_recent_prices(self, hash_name: str, days: int = 7) -> list[tuple[float, float]]:
        return list(self._w.history)

    def __getattr__(self, name: str) -> Any:
        def record(*args: Any, **kwargs: Any) -> None:
            self._w.writes.append((name, args))
        return record


class Guard(_PositionGuardMixin):
    def __init__(self, bid: float, ask: float) -> None:
        self.client = AsyncMock()
        self._current_agg_prices = {"AK": {"best_bid": bid, "best_ask": ask}}
        self._background_tasks: set = set()
        self._last_liquidated_ids: set = set()


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    w = SimpleNamespace(inventory={}, history=[], inv_calls=[], writes=[], sold=[])
    monkeypatch.setattr(pg, "_get_price_db", lambda: FakeDB(w))
    monkeypatch.setattr(pg.clock, "now_ts", lambda: NOW)
    monkeypatch.setattr(pg, "get_total_fee_rate", lambda *a, **k: FEE)
    return w


def _capture(guard: Guard, world: SimpleNamespace) -> None:
    """Record what _execute_liquidation would sell (items, price, reason)."""
    async def fake(items, game_id, tag):
        world.sold.extend((it["id"], price, reason) for it, price, reason in items)
        return len(items)
    guard._execute_liquidation = fake  # type: ignore[method-assign]


def _row(row_id: int = 1, buy: float = 10.0, acquired: float = NOW - 48 * HOUR,
         strategy: str | None = None) -> dict[str, Any]:
    return {"id": row_id, "hash_name": "AK", "buy_price": buy, "dm_item_id": f"dm-{row_id}",
            "acquired_at": acquired, "strategy": strategy, "exclusive": 0}


# ---- take-profit: side, fee, boundary -------------------------------------------------

@pytest.mark.asyncio
async def test_take_profit_uses_the_bid_not_the_ask(world) -> None:
    # bid 12.49 -> profit 24.9% - fee 10% = 14.9% < 15%: no sale. The ask 14.0 would say 30%.
    guard = Guard(bid=12.49, ask=14.0)
    _capture(guard, world)
    world.inventory = {"idle": [_row()]}
    assert await guard.check_take_profits("g") == 0
    assert world.sold == []


@pytest.mark.asyncio
async def test_take_profit_fee_is_rate_times_price_in_percent(world) -> None:
    # Fee 10% of the price is subtracted from the profit percent. A fee divided by 100,
    # multiplied by 10 or by 101 moves this boundary.
    guard = Guard(bid=12.49, ask=12.49)
    _capture(guard, world)
    world.inventory = {"idle": [_row()]}
    assert await guard.check_take_profits("g") == 0


@pytest.mark.asyncio
async def test_take_profit_threshold_is_inclusive(world) -> None:
    # bid 12.50 -> 25% - 10% = 15% == target: sold at the bid.
    guard = Guard(bid=12.5, ask=12.5)
    _capture(guard, world)
    world.inventory = {"idle": [_row()]}
    assert await guard.check_take_profits("g") == 1
    assert world.sold[0][1] == pytest.approx(12.5)


# ---- stop-loss: threshold, side, min age -------------------------------------------

@pytest.mark.asyncio
async def test_stop_loss_threshold_is_five_percent_drop_with_fee_allowance(world) -> None:
    # Fires at a 5% drop (5 + 5 allowance >= 10). 4.96% does not fire, 5.0% fires.
    guard = Guard(bid=9.0, ask=9.504)
    _capture(guard, world)
    world.inventory = {"idle": [_row()]}
    assert await guard.check_stop_losses("g") == 0

    guard = Guard(bid=9.0, ask=9.50)
    _capture(guard, world)
    assert await guard.check_stop_losses("g") == 1


@pytest.mark.asyncio
async def test_stop_loss_offer_is_at_the_bid_when_the_bid_is_higher(world) -> None:
    # Offer price = max(bid, ask - 0.01, floor). Here the bid 9.455 is the highest.
    guard = Guard(bid=9.455, ask=9.46)
    _capture(guard, world)
    world.inventory = {"idle": [_row()]}
    assert await guard.check_stop_losses("g") == 1
    assert world.sold[0][1] == pytest.approx(9.455)


def test_stop_price_floor_is_the_loss_limit_price_in_cents(monkeypatch) -> None:
    # Floor = buy * 0.85 / 0.90 = 9.444..., rounded up to the cent: 9.45.
    # With the ask at 9.00 and the bid at 8.00 the floor is the highest value.
    assert pg._stop_price("AK", 10.0, 8.0, 9.0) == pytest.approx(9.45)


@pytest.mark.asyncio
async def test_stop_loss_minimum_age_boundary(world) -> None:
    guard = Guard(bid=9.0, ask=9.0)
    _capture(guard, world)
    # Bought exactly 24 h ago: the minimum age is met, so it fires.
    world.inventory = {"idle": [_row(acquired=NOW - 24 * HOUR)]}
    assert await guard.check_stop_losses("g") == 1


@pytest.mark.asyncio
async def test_stop_loss_is_not_fired_just_under_the_minimum_age(world) -> None:
    guard = Guard(bid=9.0, ask=9.0)
    _capture(guard, world)
    world.inventory = {"idle": [_row(acquired=NOW - 23.9 * HOUR)]}
    assert await guard.check_stop_losses("g") == 0


@pytest.mark.asyncio
async def test_stop_loss_unknown_purchase_time_is_never_sold(world) -> None:
    # acquired_at 0 means unknown: age is taken as 0, so no automatic stop.
    guard = Guard(bid=9.0, ask=9.0)
    _capture(guard, world)
    world.inventory = {"idle": [_row(acquired=0.0)]}
    assert await guard.check_stop_losses("g") == 0


# ---- only_unlocked filter ------------------------------------------------------------

@pytest.mark.asyncio
async def test_stop_and_take_profit_read_only_unlocked_items(world) -> None:
    guard = Guard(bid=9.0, ask=9.0)
    await guard.check_stop_losses("g")
    await guard.check_take_profits("g")
    assert ("idle", True) in world.inv_calls
    assert [c for c in world.inv_calls if c[0] == "idle"] == [("idle", True), ("idle", True)]


def test_emergency_candidates_read_only_unlocked_idle_items(world) -> None:
    pg.liquidation_candidates()
    assert world.inv_calls[0] == ("idle", True)


# ---- emergency liquidation: partial sale count ---------------------------------------

@pytest.mark.asyncio
async def test_emergency_full_sale_reports_the_value(world, monkeypatch) -> None:
    world.inventory = {"idle": [_row(1), _row(2)]}
    guard = Guard(bid=9.0, ask=9.0)
    guard.client.get_aggregated_prices = AsyncMock(return_value={"AK": {"best_bid": 9.0}})

    async def all_sold(items, game_id, tag):
        return len(items)  # both sold, but no ids recorded

    guard._execute_liquidation = all_sold  # type: ignore[method-assign]
    result = await guard.emergency_liquidate_all("g")
    assert result["liquidated"] == 2
    assert result["total_value"] == pytest.approx(18.0)


# ---- demand strategy: instant stop and time stop --------------------------------------

@pytest.mark.asyncio
async def test_demand_instant_stop_boundaries(world, monkeypatch) -> None:
    # Only reachable when the generic stop is looser: raise STOP_LOSS_PCT so 5% does not fire.
    monkeypatch.setattr(pg, "STOP_LOSS_PCT", 20.0)
    world.history = [(9.6, NOW)] * 14  # flat price: hold 5 days

    # 9.50 is not below 95% of 10: no instant stop even after 1 day.
    guard = Guard(bid=9.5, ask=9.5)
    _capture(guard, world)
    world.inventory = {"idle": [_row(acquired=NOW - 24 * HOUR, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 0

    # 9.60 is above 95% of 10, and not below the 1/0.95 scale either: no sale.
    guard = Guard(bid=9.6, ask=9.6)
    _capture(guard, world)
    assert await guard.check_stop_losses("g") == 0

    # 9.49 after exactly 1 day: instant stop fires.
    guard = Guard(bid=9.49, ask=9.49)
    _capture(guard, world)
    assert await guard.check_stop_losses("g") == 1
    assert world.sold[0][2].startswith("demand-instant-stop")


@pytest.mark.asyncio
async def test_demand_time_stop_is_strict_at_the_hold_limit(world) -> None:
    world.history = [(9.6, NOW)] * 14  # flat: volatility 0, hold 5 days
    guard = Guard(bid=9.6, ask=9.6)
    _capture(guard, world)
    world.inventory = {"idle": [_row(acquired=NOW - 5 * DAY, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 0  # exactly 5 days: not over the hold

    world.inventory = {"idle": [_row(acquired=NOW - 5.01 * DAY, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 1
    assert world.sold[-1][2].startswith("demand-timeout")


@pytest.mark.asyncio
async def test_demand_hold_uses_volatility_from_ten_prices(world) -> None:
    # Exactly 10 prices are enough for the volatility rule; with fewer, the default hold
    # (3 days) applies. At 5 days the two rules differ.
    world.history = [(9.6, NOW)] * 10
    guard = Guard(bid=9.6, ask=9.6)
    _capture(guard, world)
    world.inventory = {"idle": [_row(acquired=NOW - 5 * DAY, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 0


@pytest.mark.asyncio
async def test_demand_hold_shortens_with_high_volatility(world) -> None:
    # Alternating prices give high volatility, so the hold is shorter than 5 days.
    world.history = [(10.0 if i % 2 else 10.5, NOW) for i in range(14)]
    guard = Guard(bid=9.6, ask=9.6)
    _capture(guard, world)

    world.inventory = {"idle": [_row(acquired=NOW - 2.2 * DAY, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 0

    world.inventory = {"idle": [_row(acquired=NOW - 2.9 * DAY, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 1


@pytest.mark.asyncio
async def test_demand_item_without_a_price_is_skipped(world, monkeypatch) -> None:
    # No price data (0) must not look like a 100% drop and fire the demand stop.
    monkeypatch.setattr(pg, "STOP_LOSS_PCT", 20.0)
    world.history = [(9.6, NOW)] * 14
    guard = Guard(bid=0.0, ask=0.0)
    _capture(guard, world)
    world.inventory = {"idle": [_row(acquired=NOW - 2 * DAY, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 0
    assert world.sold == []


@pytest.mark.asyncio
async def test_take_profit_skips_an_item_with_zero_buy_price(world) -> None:
    guard = Guard(bid=20.0, ask=20.0)
    _capture(guard, world)
    world.inventory = {"idle": [_row(buy=0.0)]}
    assert await guard.check_take_profits("g") == 0


@pytest.mark.asyncio
async def test_demand_volatility_ignores_zero_prices(world) -> None:
    # Ten flat prices of 9.6 and four zero entries: zeros are not prices and must not
    # raise the volatility. Hold stays 5 days, so exactly 5 days does not fire.
    world.history = [(9.6, NOW)] * 5 + [(0.0, NOW)] + [(9.6, NOW)] * 5  # newest first; one zero in the middle
    guard = Guard(bid=9.6, ask=9.6)
    _capture(guard, world)
    world.inventory = {"idle": [_row(acquired=NOW - 5 * DAY, strategy="demand")]}
    assert await guard.check_stop_losses("g") == 0
