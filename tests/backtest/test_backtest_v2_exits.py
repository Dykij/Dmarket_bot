# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""Backtest v2: sales, unlocking, daily loss and capital velocity."""

from __future__ import annotations

import logging
from typing import Any

import pytest

import src.config as cfg_mod
from src.db.price_history import price_db
from src.utils.fee_utils import get_sell_fee_rate
from tests.backtest._backtest_v2_helpers import (  # noqa: F401
    TITLE_A,
    TITLE_B,
    WARMUP_END,
    _clean_price_db_tables,
    _disable_capital_velocity,
    _quote,
    _run_bt,
)


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_f_exit_after_168h_at_bid_preserves_ask() -> None:
    """(е) Выход через 168 ч по bid (на валидном тике ask >= bid), ask того же тика сохранён."""
    t0 = WARMUP_END + 300
    t_exit = t0 + 168 * 3600
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
        (t_exit, {TITLE_A: _quote(TITLE_A, ask=1.30, bid=1.20, offer_id=f"{TITLE_A}#2", created_at=t_exit)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["closed_trades_count"] == 1
    tr = res["closed_trades"][0]
    assert tr["buy_price"] == pytest.approx(1.00)
    assert tr["sell_price"] == pytest.approx(1.20)
    assert tr["ask_at_exit"] == pytest.approx(1.30)
    assert tr["exit_ts"] == t_exit
    assert tr["hold_seconds"] == 168 * 3600


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_g_invalid_exit_tick_skipped_increments_shift_counter() -> None:
    """(ж) Невалидный тик выхода (ask < bid или отсутствует) пропускается, счётчик сдвигов = 1."""
    t0 = WARMUP_END + 300
    t_invalid = t0 + 168 * 3600
    t_valid = t_invalid + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
        # Invalid exit tick: ask < bid (O3)
        (t_invalid, {TITLE_A: _quote(TITLE_A, ask=1.05, bid=1.15, offer_id=f"{TITLE_A}#2", created_at=t_invalid)}),
        (t_valid, {TITLE_A: _quote(TITLE_A, ask=1.30, bid=1.20, offer_id=f"{TITLE_A}#3", created_at=t_valid)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["exit_shift_count"] == 1
    assert res["closed_trades_count"] == 1
    assert res["closed_trades"][0]["exit_ts"] == t_valid


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_h_saturation_slot_freed_after_sale(_disable_capital_velocity: Any) -> None:
    """(з) Насыщение MAX_SAME_ITEM_HOLDINGS=1 блокирует #2 до продажи #1 и разрешает #3 после продажи."""
    # Set MAX_SAME_ITEM_HOLDINGS=1 via fixture-style restore + BacktestConfig so saturation is reached at 1 item
    orig_max_holdings = cfg_mod.Config.MAX_SAME_ITEM_HOLDINGS
    cfg_mod.Config.MAX_SAME_ITEM_HOLDINGS = 1
    try:
        t0 = WARMUP_END + 300
        t_blocked = t0 + 300
        t_exit = t0 + 168 * 3600
        t_after = t_exit + 300
        timeline = [
            (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
            # New episode #2 while #1 is held -> must be blocked by Saturation Limit (1)
            (t_blocked, {TITLE_A: _quote(TITLE_A, ask=1.05, bid=1.25, offer_id=f"{TITLE_A}#2", created_at=t_blocked)}),
            # Exit #1 at valid tick
            (t_exit, {TITLE_A: _quote(TITLE_A, ask=1.30, bid=1.20, offer_id=f"{TITLE_A}#3", created_at=t_exit)}),
            # New episode #3 after #1 is sold -> slot is free, bought
            (t_after, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#4", created_at=t_after)}),
        ]
        res = await _run_bt(
            timeline,
            start_balance_usd=1000.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[TITLE_A],
            capital_velocity_enabled=False,
            max_same_item_holdings=1,
        )
    finally:
        cfg_mod.Config.MAX_SAME_ITEM_HOLDINGS = orig_max_holdings

    missed = price_db.state_conn.execute(
        "SELECT reason FROM missed_opportunities WHERE hash_name = ?", (TITLE_A,)
    ).fetchall()
    assert any("Saturation" in str(r["reason"]) for r in missed)
    assert res["closed_trades_count"] == 1
    assert res["open_positions_count"] == 1
    assert len(res["buy_trades"]) == 2
    assert res["buy_trades"][1]["tick_ts"] == t_after


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_i_daily_realized_pnl_after_buy_and_sell_no_double_count() -> None:
    """(и) Реализованный PnL дня в один UTC-день после buy и sell = bid - buy - fee (отрицательный контроль != pnl - buy)."""
    # t0 = 1792673700 (2026-10-22 12:55:00 UTC); t1 = t0 + 3600 (2026-10-22 13:55:00 UTC) -> same UTC day
    t0 = WARMUP_END + 300
    t1 = t0 + 3600
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
        (t1, {TITLE_A: _quote(TITLE_A, ask=1.30, bid=1.20, offer_id=f"{TITLE_A}#2", created_at=t1)}),
    ]
    res = await _run_bt(
        timeline,
        start_balance_usd=1000.0,
        warmup_end_ts=WARMUP_END,
        trade_lock_hours=1,
        tracked_titles=[TITLE_A],
    )

    expected_fee = 1.20 * get_sell_fee_rate()
    expected_pnl = 1.20 - 1.00 - expected_fee
    assert res["closed_trades_count"] == 1
    assert res["closed_trades"][0]["pnl"] == pytest.approx(expected_pnl)
    assert res["daily_realized_pnl"] == pytest.approx(expected_pnl)
    # Negative control: if buy (-1.00) were counted in daily_realized_pnl, it would equal expected_pnl - 1.00
    assert res["daily_realized_pnl"] != pytest.approx(expected_pnl - 1.00)


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_p_o1_unlocked_position_sold_before_buys_same_tick() -> None:
    """(р) О1: позиция, разблокированная на тике t, продаётся до покупок этого тика и выручка доступна в нём же."""
    t0 = WARMUP_END + 300
    t_exit = t0 + 168 * 3600
    # Start with $500.00 (1.0% reserve/peak < 2% DynamicRiskManager soft-halt) and 3% balance-aware price cap (floor $1.00):
    # Buy TITLE_A at $1.00 (cash=$499.00 -> dynamic_max_price=$14.97 < $15.00).
    # At t_exit: O1 sells TITLE_A at bid=$550.00 (net=522.50 -> cash=$1021.50 -> dynamic_max_price=min($30.65, $20.00)=$20.00, velocity>=0.5x).
    # On the same tick t_exit, TITLE_B at ask=$15.00, bid=$18.00 is bought ONLY because O1 sold TITLE_A first!
    orig_floor = cfg_mod.Config.MAX_SNIPING_PRICE_FLOOR
    orig_frac = cfg_mod.Config.MAX_SNIPING_PRICE_BALANCE_FRACTION
    cfg_mod.Config.MAX_SNIPING_PRICE_FLOOR = 1.0
    cfg_mod.Config.MAX_SNIPING_PRICE_BALANCE_FRACTION = 0.03
    try:
        timeline = [
            (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
            (
                t_exit,
                {
                    TITLE_A: _quote(TITLE_A, ask=560.00, bid=550.00, offer_id=f"{TITLE_A}#2", created_at=t_exit),
                    TITLE_B: _quote(TITLE_B, ask=15.00, bid=18.00, offer_id=f"{TITLE_B}#1", created_at=t_exit),
                },
            ),
        ]
        res = await _run_bt(
            timeline,
            start_balance_usd=500.00,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[TITLE_A, TITLE_B],
        )
    finally:
        cfg_mod.Config.MAX_SNIPING_PRICE_FLOOR = orig_floor
        cfg_mod.Config.MAX_SNIPING_PRICE_BALANCE_FRACTION = orig_frac

    assert res["closed_trades_count"] == 1
    assert res["closed_trades"][0]["title"] == TITLE_A
    open_items = price_db.get_virtual_inventory(status="idle", only_unlocked=False)
    assert any(it["hash_name"] == TITLE_B for it in open_items)


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
@pytest.mark.parametrize(("enabled", "positions", "skips"), [(None, 2, 0), (True, 1, 1)])
async def test_x_capital_velocity_blocks_second_buy_only_when_enabled(
    caplog: pytest.LogCaptureFixture, enabled: bool | None, positions: int, skips: int
) -> None:
    """(x) Проверка оборота по умолчанию выключена (2026-12-17); включённая блокирует второй эпизод после первой покупки."""
    t0 = WARMUP_END + 300
    t1 = t0 + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
        (t1, {TITLE_A: _quote(TITLE_A, ask=1.05, bid=1.25, offer_id=f"{TITLE_A}#2", created_at=t1)}),
    ]
    with caplog.at_level(logging.INFO):
        res = await _run_bt(
            timeline,
            start_balance_usd=1000.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[TITLE_A],
            capital_velocity_enabled=enabled,
        )

    assert res["open_positions_count"] == positions
    assert res["velocity_skips"] == skips
    assert ("[VELOCITY] 0.00x < 0.5x. Skipping." in caplog.text) == bool(skips)
