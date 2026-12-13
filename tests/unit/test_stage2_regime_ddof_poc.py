"""Audit 2026-12-13, stage 2 part 2 (S8-S10): Bollinger ddof, market regime in ranking, POC in sell price."""

from __future__ import annotations

import statistics
from typing import Any
from unittest.mock import patch

import pytest

from src.analysis.microstructure.volatility import bollinger_bands
from src.core.target_sniping import ranking
from src.core.target_sniping import resale_pricing


# ---------- S8: Bollinger uses the population sigma ----------

def test_s8_bollinger_population_sigma() -> None:
    prices = [float(p) for p in range(1, 21)]  # 1..20
    upper, middle, lower = bollinger_bands(prices, period=20, num_std=2.0)  # type: ignore[misc]
    sigma = statistics.pstdev(prices)  # ddof=0; sample sigma would be statistics.stdev
    assert middle == pytest.approx(10.5)
    assert upper == pytest.approx(round(10.5 + 2 * sigma, 4))
    assert lower == pytest.approx(round(10.5 - 2 * sigma, 4))
    assert upper != pytest.approx(round(10.5 + 2 * statistics.stdev(prices), 4))


# ---------- S9: one market observation per ranking call ----------

def _item(title: str) -> dict[str, Any]:
    return {"title": title, "priceCents": 100}


def _agg(asks: dict[str, float]) -> dict[str, dict[str, Any]]:
    return {t: {"best_bid": a * 0.9, "best_ask": a, "ask_count": 5, "bid_count": 5} for t, a in asks.items()}


@pytest.fixture(autouse=True)
def _fresh_regime() -> Any:
    ranking.reset_regime_state()
    yield
    ranking.reset_regime_state()


def test_s9_regime_independent_of_item_order() -> None:
    titles = [f"T{i}" for i in range(8)]
    cycles = [
        {t: 10.0 for t in titles},
        {t: 10.0 * (1 + 0.03 * (i % 3)) for i, t in enumerate(titles)},
        {t: 9.5 + 0.1 * i for i, t in enumerate(titles)},
    ]
    results = []
    for order in (titles, titles[::-1]):
        ranking.reset_regime_state()
        mults = []
        for asks in cycles:
            agg = _agg({t: asks[t] for t in order})
            mults.append(ranking._update_market_regime(agg))
        results.append((mults, ranking._get_regime_detector().state.p_trending))
    assert results[0] == results[1]


def test_s9_first_call_neutral_and_single_update_per_call() -> None:
    titles = [f"T{i}" for i in range(6)]
    assert ranking._update_market_regime(_agg({t: 10.0 for t in titles})) == 1.0  # no previous asks
    det = ranking._get_regime_detector()
    with patch.object(det, "update", wraps=det.update) as upd:
        ranking._update_market_regime(_agg({t: 10.5 for t in titles}))
    assert upd.call_count == 1
    change, vol = upd.call_args.args
    assert change == pytest.approx(0.05)
    assert vol == pytest.approx(0.05)  # one market change so far -> |change|


def test_s9_too_few_titles_do_not_update() -> None:
    ranking._update_market_regime(_agg({"A": 10.0, "B": 10.0}))
    det = ranking._get_regime_detector()
    with patch.object(det, "update") as upd:
        ranking._update_market_regime(_agg({"A": 11.0, "B": 11.0}))
    upd.assert_not_called()


def test_s9_titles_missing_now_are_forgotten_and_none_tolerated() -> None:
    titles = [f"T{i}" for i in range(6)]
    ranking._update_market_regime(_agg({t: 10.0 for t in titles}))
    agg = _agg({t: 11.0 for t in titles[:3]})
    agg["BAD"] = None  # type: ignore[assignment]
    ranking._update_market_regime(agg)  # must not raise
    assert set(ranking._prev_best_ask) == set(titles[:3])


def test_s9_rank_calls_regime_once_per_call() -> None:
    items = [_item(f"T{i}") for i in range(6)]
    agg = _agg({f"T{i}": 10.0 for i in range(6)})
    with patch.object(ranking, "_update_market_regime", return_value=1.0) as upd:
        ranking.rank_candidates_by_spread(items, agg)
    assert upd.call_count == 1


# ---------- S10: POC pulls the sell reference price ----------

def _cfg(monkeypatch: pytest.MonkeyPatch, *, enabled: bool) -> None:
    c = resale_pricing.Config
    for name, val in (
        ("AS_ENABLED", False),
        ("VWAP_BANDS_ENABLED", False),
        ("DOM_GAP_ENABLED", False),
        ("VOLUME_PROFILE_ENABLED", enabled),
        ("VP_REFINEMENT_ENABLED", True),
        ("VP_POC_WEIGHT", 0.3),
        ("VP_NUM_BUCKETS", 10),
    ):
        monkeypatch.setattr(c, name, val)


def _trades(prices: list[float]) -> list[dict[str, float]]:
    return [{"price": p} for p in prices]


async def _list_price(monkeypatch: pytest.MonkeyPatch, trades: list[dict[str, float]], cs: float, target: float) -> float:
    async def _run_in_thread(fn: Any, *args: Any) -> Any:
        assert fn == resale_pricing.price_db.get_trade_history  # bound methods: ==, not is
        return trades

    monkeypatch.setattr(resale_pricing.price_db, "run_in_thread", _run_in_thread)
    return await resale_pricing.calculate_list_price("T", 5.0, cs, target)


async def test_s10_poc_off_by_default_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    _cfg(monkeypatch, enabled=False)
    lp = await _list_price(monkeypatch, _trades([12.0] * 10), cs=10.0, target=6.0)
    assert lp == round(min(10.0 * 0.97, 10.0 - resale_pricing.LIST_PRICE_DISCOUNT), 2)


async def test_s10_poc_blends_reference_price(monkeypatch: pytest.MonkeyPatch) -> None:
    _cfg(monkeypatch, enabled=True)
    trades = _trades([12.0] * 8 + [8.0, 16.0])  # POC bucket centre near 12
    from src.analysis.microstructure import volume_profile_poc

    poc = volume_profile_poc(trades, 10)
    assert poc is not None
    lp = await _list_price(monkeypatch, trades, cs=10.0, target=6.0)
    cs = 0.7 * 10.0 + 0.3 * poc
    assert lp == round(min(cs * 0.97, cs - resale_pricing.LIST_PRICE_DISCOUNT), 2)


async def test_s10_poc_never_pulls_list_price_below_target_sell(monkeypatch: pytest.MonkeyPatch) -> None:
    _cfg(monkeypatch, enabled=True)
    target = 9.5
    lp = await _list_price(monkeypatch, _trades([2.0] * 10), cs=10.0, target=target)
    assert lp >= target  # the final list price, not only cs_price, keeps the margin


@pytest.mark.parametrize("buy", [1.2, 7.77, 13.37, 55.55, 99.99, 123.45])
async def test_s10_unrounded_target_sell_after_rounding(monkeypatch: pytest.MonkeyPatch, buy: float) -> None:
    # target_sell from resale_prod._min_list_price is not a whole cent; after round(..., 2)
    # the list price must still be >= target_sell (was up to $0.005 below).
    _cfg(monkeypatch, enabled=True)
    target = buy * 1.03 / 0.95
    lp = await _list_price(monkeypatch, _trades([0.5] * 10), cs=target * 1.5, target=target)
    assert lp >= target


async def test_s10_poc_does_not_raise_low_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    # cs already below the floor (pre-existing case): a lower POC must not push it up to the floor.
    _cfg(monkeypatch, enabled=True)
    lp = await _list_price(monkeypatch, _trades([2.0] * 10), cs=9.6, target=9.5)
    assert lp == round(min(9.6 * 0.97, 9.6 - resale_pricing.LIST_PRICE_DISCOUNT), 2)


async def test_s10_poc_above_price_raises_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _cfg(monkeypatch, enabled=True)
    lp = await _list_price(monkeypatch, _trades([20.0] * 10), cs=10.0, target=6.0)
    cs = 0.7 * 10.0 + 0.3 * 20.0
    assert lp == round(min(cs * 0.97, cs - resale_pricing.LIST_PRICE_DISCOUNT), 2)


async def test_s10_too_few_trades_no_change(monkeypatch: pytest.MonkeyPatch) -> None:
    _cfg(monkeypatch, enabled=True)
    lp = await _list_price(monkeypatch, _trades([20.0] * 3), cs=10.0, target=6.0)
    assert lp == round(min(10.0 * 0.97, 10.0 - resale_pricing.LIST_PRICE_DISCOUNT), 2)
