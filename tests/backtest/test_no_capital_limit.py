# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""Signal test without a capital limit: money rules never decide, the entry rule still does."""

from __future__ import annotations

from typing import Any

import pytest

import src.config as cfg_mod
from backtest.fake_client import TickQuote
from backtest.sleep_tracker import SleepTracker
from src.db.price_history import price_db
from tests.backtest._backtest_v2_helpers import (  # noqa: F401
    WARMUP_END,
    _clean_price_db_tables,
    _quote,
    _run_bt,
)

STEP = 300
LOCK = 168 * 3600
T_BUY = WARMUP_END + STEP
T_EXIT = T_BUY + LOCK
T_BUY2 = T_EXIT + STEP
TITLES = [f"Synthetic Skin {i:03d} (Field-Tested)" for i in range(120)]


@pytest.fixture(autouse=True)
def _fast_sleep() -> Any:
    """The bot paces its requests (0.4 s a title); offline there is nothing to pace."""
    tracker = SleepTracker(fast_sleep=True, max_calls_per_tick=10**6)
    tracker.install()
    try:
        yield
    finally:
        tracker.uninstall()


@pytest.fixture(autouse=True)
def _leave_no_state() -> Any:
    """240 buys stay in the saved risk state as today's trades and would block buys in later tests."""
    yield
    _wipe_db()


def _price(i: int) -> float:
    return round(2.0 + 0.1 * i, 2)  # 2.00 .. 13.90


def _timeline(titles: list[str]) -> list[tuple[int, dict[str, TickQuote]]]:
    """Every title offers a trade (bid 1.5 x ask) twice; the exit in between is a loss of 40%+."""
    def tick(ts: int, bid_mult: float, ask_mult: float, episode: int) -> tuple[int, dict[str, TickQuote]]:
        quotes = {}
        for title in titles:
            p = _price(TITLES.index(title))
            ask = round(p * ask_mult, 2)
            quotes[title] = _quote(title, ask=ask, bid=round(p * bid_mult, 2),
                                   offer_id=f"{title}#{episode}", created_at=ts)
        return ts, quotes

    return [
        tick(T_BUY, 1.5, 1.0, 1),
        tick(T_EXIT, 0.6, 1.02, 2),
        tick(T_BUY2, 1.5, 1.0, 3),
    ]


def _wipe_db() -> None:
    for conn in (price_db.state_conn, price_db.history_conn):
        for (table,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall():
            conn.execute(f"DELETE FROM {table}")
        conn.commit()


def _key(trades: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return sorted((t["title"], t["tick_ts"], t["buy_price"]) for t in trades)


@pytest.mark.asyncio
async def test_real_balance_buys_a_few_titles_and_no_limit_buys_all() -> None:
    small = await _run_bt(_timeline(TITLES)[:1], start_balance_usd=43.0, tracked_titles=TITLES)
    assert 0 < len(small["buy_trades"]) < 10
    assert small["no_capital_limit"] is False


@pytest.mark.asyncio
async def test_no_limit_buys_every_signal_twice_after_120_losses() -> None:
    res = await _run_bt(_timeline(TITLES), tracked_titles=TITLES, no_capital_limit=True,
                        capital_velocity_enabled=True)
    first = [b for b in res["buy_trades"] if b["tick_ts"] == T_BUY]
    second = [b for b in res["buy_trades"] if b["tick_ts"] == T_BUY2]
    assert {b["title"] for b in first} == set(TITLES)
    assert res["closed_trades_count"] == 120 and all(t["pnl"] < 0 for t in res["closed_trades"])
    # $10 daily loss, 3 losses in a row, Kelly, 30 items / $100 of inventory: none of them stops the signal
    assert {b["title"] for b in second} == set(TITLES)
    assert res["no_capital_limit"] is True


@pytest.mark.asyncio
async def test_titles_do_not_influence_each_other() -> None:
    """The trades of a title are the same alone and together with 119 others."""
    joint = await _run_bt(_timeline(TITLES), tracked_titles=TITLES, no_capital_limit=True)
    for title in (TITLES[0], TITLES[60], TITLES[119]):
        _wipe_db()
        alone = await _run_bt(_timeline([title]), tracked_titles=[title], no_capital_limit=True)
        assert _key(alone["buy_trades"]) == _key([b for b in joint["buy_trades"] if b["title"] == title])


@pytest.mark.asyncio
async def test_entry_rule_still_rejects_a_normal_book() -> None:
    """Money is unlimited, the rule is not: bid below ask is no trade."""
    t = TITLES[5]
    res = await _run_bt(
        [(T_BUY, {t: _quote(t, ask=5.0, bid=4.9, offer_id="x#1", created_at=T_BUY, bid_count=900)})],
        tracked_titles=[t], no_capital_limit=True,
    )
    assert res["buy_trades"] == []


@pytest.mark.asyncio
async def test_config_and_strategy_settings_are_untouched_afterwards() -> None:
    cfg = cfg_mod.Config
    keys = ("CAPITAL_VELOCITY_ENABLED", "MAX_SCAN_TITLES",
            "MAX_TOTAL_INVENTORY_VALUE", "MAX_TOTAL_INVENTORY_ITEMS", "MAX_SAME_ITEM_HOLDINGS",
            "MIN_SPREAD_PCT", "MAX_PRICE_USD")
    before = {k: getattr(cfg, k) for k in keys}
    res = await _run_bt(_timeline(TITLES)[:1], tracked_titles=TITLES, no_capital_limit=True)
    assert {k: getattr(cfg, k) for k in keys} == before
    # rules of the strategy, not of the wallet
    assert res["applied_config"]["MAX_SAME_ITEM_HOLDINGS"] == before["MAX_SAME_ITEM_HOLDINGS"]
    assert res["applied_config"]["MIN_SPREAD_PCT"] == before["MIN_SPREAD_PCT"]


@pytest.mark.asyncio
async def test_buys_carry_the_rank_of_the_bots_own_scan() -> None:
    """The bot looks only at the 100 cheapest titles: rank > 100 is a signal it would never see."""
    res = await _run_bt(_timeline(TITLES)[:1], tracked_titles=TITLES, no_capital_limit=True)
    rank = {b["title"]: b["scan_rank"] for b in res["buy_trades"]}
    assert rank[TITLES[0]] == 1 and rank[TITLES[99]] == 100 and rank[TITLES[119]] == 120
