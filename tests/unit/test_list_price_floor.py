"""The final list price must keep the required margin after the sell fee.

Bug: resale_prod checks best_bid >= target_sell BEFORE the ~3% listing discount, so an item
with best_bid in [target_sell, target_sell / 0.97) was listed below target_sell, and near the
lower edge below break-even (buy 10.00 -> listed 10.52 -> 9.994 after the 5% fee).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import Config
from src.core.target_sniping import resale_pricing, resale_prod
from src.core.target_sniping.resale_prod import _min_list_price, _ResaleProdMixin

FEE = 0.05
MARGIN_PCT = 3.0


@pytest.fixture(autouse=True)
def _default_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    for flag in ("AS_ENABLED", "VWAP_BANDS_ENABLED", "VOLUME_PROFILE_ENABLED", "DOM_GAP_ENABLED"):
        monkeypatch.setattr(Config, flag, False)


@pytest.mark.parametrize("buy", [0.5, 1.2, 7.77, 10.0, 13.37, 50.0, 99.99, 123.45])
@pytest.mark.parametrize("bid_over_target", [1.0, 1.0001, 1.015, 1.0299, 1.05, 1.5])
async def test_list_price_keeps_margin_after_fee(buy: float, bid_over_target: float) -> None:
    target = _min_list_price(buy, MARGIN_PCT, FEE)
    price = await resale_pricing.calculate_list_price("T", buy, target * bid_over_target, target)
    assert price >= target
    assert price * (1 - FEE) >= buy * (1 + MARGIN_PCT / 100.0) - 1e-9
    assert price == round(price, 2)


async def test_floor_is_the_nearest_cent_above_target() -> None:
    target = _min_list_price(10.0, MARGIN_PCT, FEE)  # 10.8421...
    assert await resale_pricing.calculate_list_price("T", 10.0, 10.8431, target) == 10.85


async def test_price_above_the_floor_is_unchanged() -> None:
    target = _min_list_price(10.0, MARGIN_PCT, FEE)
    assert await resale_pricing.calculate_list_price("T", 10.0, 12.0, target) == 11.64


async def test_reservation_price_discount_cannot_break_the_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """A-S sets cs_price to at least target_sell * 1.01; the 3% discount then took it below target."""
    monkeypatch.setattr(Config, "AS_ENABLED", True)

    async def _run(fn: Any, *args: Any) -> Any:
        return []

    monkeypatch.setattr(resale_pricing.price_db, "run_in_thread", _run)
    monkeypatch.setattr("src.analysis.microstructure.reservation_price", lambda **_: 0.0)
    target = _min_list_price(10.0, MARGIN_PCT, FEE)
    assert await resale_pricing.calculate_list_price("T", 10.0, 12.0, target) >= target


async def test_prod_listing_sends_a_price_with_margin(monkeypatch: pytest.MonkeyPatch) -> None:
    """End to end through _prod_list_unlocked: the price sent to DMarket is not below target_sell."""
    mixin = MagicMock(spec=_ResaleProdMixin)
    mixin.client = AsyncMock()
    mixin._dom_cache = None
    mixin._background_tasks = set()
    mixin._current_agg_prices = {"Item": {"best_bid": 10.8431, "best_ask": 11.5}}
    mixin.client.create_sell_offers_batch = AsyncMock(side_effect=RuntimeError("stop after the request"))
    db = MagicMock()
    db.run_in_thread = AsyncMock(return_value=[])
    monkeypatch.setattr(resale_prod, "price_db", db)
    monkeypatch.setattr(resale_prod, "get_total_fee_rate", lambda *_: FEE)
    monkeypatch.setattr("src.core.target_sniping.resale_constants.LIST_MIN_MARGIN_PCT", MARGIN_PCT)

    await _ResaleProdMixin._prod_list_unlocked(
        mixin,
        [{"id": 1, "hash_name": "Item", "buy_price": 10.0, "dm_item_id": "dm_1", "list_error": None}],
        "a8db",
    )

    payload = mixin.client.create_sell_offers_batch.await_args.args[1]
    assert payload == [{"item_id": "dm_1", "price_usd": 10.85}]


@pytest.mark.parametrize("flag", ["AS_ENABLED", "VWAP_BANDS_ENABLED", "VOLUME_PROFILE_ENABLED"])
@pytest.mark.parametrize("trades", [[], [5.0] * 10, [10.0, 12.0, 9.0, 14.0, 11.0, 10.5], [40.0] * 10])
@pytest.mark.parametrize("bid", [10.85, 12.0, 30.0])
async def test_no_price_model_can_break_the_floor(monkeypatch: pytest.MonkeyPatch, flag: str, trades: list, bid: float) -> None:
    """Real formulas on real-shaped history: whatever they suggest, the fee and the margin stay covered."""
    monkeypatch.setattr(Config, flag, True)
    monkeypatch.setattr(Config, "VP_REFINEMENT_ENABLED", True)

    async def _run(fn: Any, *args: Any) -> Any:
        if fn == resale_pricing.price_db.get_recent_prices:
            return [(p, 1000 + i) for i, p in enumerate(trades)]
        if fn == resale_pricing.price_db.get_trade_history:
            return [{"price": p, "timestamp": 1000 + i, "side": 1} for i, p in enumerate(trades)]
        return []

    monkeypatch.setattr(resale_pricing.price_db, "run_in_thread", _run)
    target = _min_list_price(10.0, MARGIN_PCT, FEE)
    price = await resale_pricing.calculate_list_price("T", 10.0, bid, target)
    assert price * (1 - FEE) >= 10.0 * (1 + MARGIN_PCT / 100) - 1e-9


@pytest.mark.parametrize("book", [[], [10.9], [10.5, 10.9, 14.0], [5.0, 20.0]])
async def test_gap_in_the_book_cannot_break_the_floor(monkeypatch: pytest.MonkeyPatch, book: list[float]) -> None:
    monkeypatch.setattr(Config, "DOM_GAP_ENABLED", True)
    target = _min_list_price(10.0, MARGIN_PCT, FEE)
    listings = [{"price": {"USD": str(int(p * 100))}, "priceCents": str(int(p * 100))} for p in book]
    price = await resale_pricing.calculate_list_price("T", 10.0, 12.0, target, {"T": listings})
    assert price * (1 - FEE) >= 10.0 * (1 + MARGIN_PCT / 100) - 1e-9
