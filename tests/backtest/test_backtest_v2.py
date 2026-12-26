# ruff: noqa: F811  (pytest fixtures imported from the helpers module)
"""Synthetic tests for backtest v2 (§7 a-w)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backtest.fake_client import FakeDMarketClient
from backtest.snapshots import DEFAULT_MIN_RUN_ID, load_snapshots_from_dir
from src.db.price_history import price_db
from tests.backtest._backtest_v2_helpers import (  # noqa: F401
    TITLE_A,
    WARMUP_END,
    _clean_price_db_tables,
    _disable_capital_velocity,
    _quote,
    _run_bt,
    _set_cfg,
    _write_snap_gz,
    logger,
)


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_a_buy_at_best_ask_price_cents() -> None:
    """(а) Покупка по ask (priceCents = round(best_ask * 100)) на перевёрнутом стакане."""
    t0 = WARMUP_END + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    logs = price_db.state_conn.execute("SELECT decision, reason, details FROM decision_logs").fetchall()
    for row in logs:
        logger.info("decision=%s reason=%s details=%s", row["decision"], row["reason"], row["details"])

    inv = price_db.get_virtual_inventory(status="idle", only_unlocked=False)
    assert res["open_positions_count"] == 1
    assert len(inv) == 1
    assert inv[0]["hash_name"] == TITLE_A
    assert float(inv[0]["buy_price"]) == pytest.approx(1.00)
    assert len(res["buy_trades"]) == 1
    assert res["buy_trades"][0]["inverted"] is True
    assert res["buy_trades"][0]["ask"] == pytest.approx(1.00)
    assert res["buy_trades"][0]["bid"] == pytest.approx(1.15)


@pytest.mark.asyncio
async def test_o3b_no_buy_on_inverted_tick() -> None:
    """O3b: при buy_inverted=False на перевёрнутом тике (ask < bid) оффер не выставляется, покупки нет."""
    t0 = WARMUP_END + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
    ]
    res = await _run_bt(
        timeline,
        start_balance_usd=1000.0,
        warmup_end_ts=WARMUP_END,
        tracked_titles=[TITLE_A],
        buy_inverted=False,
    )
    assert res["open_positions_count"] == 0
    assert len(res["buy_trades"]) == 0
    assert res["buy_inverted"] is False


@pytest.mark.asyncio
async def test_o3b_buys_on_normal_tick() -> None:
    """O3b: при buy_inverted=False нормальный стакан (ask >= bid) даёт оффер, перевёрнутый — нет."""
    t0 = WARMUP_END + 300
    client = FakeDMarketClient(
        balance_provider=lambda: 1000.0, warmup_end_ts=WARMUP_END, buy_inverted=False
    )
    client.set_tick(t0, {TITLE_A: _quote(TITLE_A, ask=1.20, bid=1.10, offer_id="n#1", created_at=t0)})
    normal = await client.get_market_items_v2("a8db", title=TITLE_A)
    assert len(normal["items"]) == 1
    client.set_tick(t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id="i#1", created_at=t0)})
    inverted = await client.get_market_items_v2("a8db", title=TITLE_A)
    assert len(inverted["items"]) == 0


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_b_same_episode_not_bought_twice(_disable_capital_velocity: Any) -> None:
    """(б) Тот же эпизод не покупается дважды; новый эпизод (другой ask) покупается."""
    t0 = WARMUP_END + 300
    t1 = t0 + 300
    t2 = t1 + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
        (t1, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
        (t2, {TITLE_A: _quote(TITLE_A, ask=1.05, bid=1.25, offer_id=f"{TITLE_A}#2", created_at=t2)}),
    ]
    res = await _run_bt(
        timeline,
        start_balance_usd=1000.0,
        warmup_end_ts=WARMUP_END,
        tracked_titles=[TITLE_A],
        capital_velocity_enabled=False,
    )
    assert res["open_positions_count"] == 2
    assert len(res["buy_trades"]) == 2
    assert res["buy_trades"][0]["tick_ts"] == t0
    assert res["buy_trades"][1]["tick_ts"] == t2


def test_c_new_price_creates_new_offer_id(tmp_path: Path) -> None:
    """(в) Новая цена между тиками с best_ask > 0 создаёт новый offerId и обновляет createdAt (О3)."""
    t0 = WARMUP_END + 300
    t1 = t0 + 300
    t2 = t1 + 300
    _write_snap_gz(
        tmp_path,
        f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [
            (t0, TITLE_A, 1.00, 1.15, 10, 200),
            (t1, TITLE_A, 1.00, 1.15, 10, 200),
            (t2, TITLE_A, 1.05, 1.20, 10, 200),
        ],
    )
    timeline = load_snapshots_from_dir(tmp_path, min_run_id=DEFAULT_MIN_RUN_ID)
    assert len(timeline) == 3
    q0 = timeline[0][1][TITLE_A]
    q1 = timeline[1][1][TITLE_A]
    q2 = timeline[2][1][TITLE_A]
    assert q0.offer_id == f"{TITLE_A}#1" and q0.created_at == t0
    assert q1.offer_id == f"{TITLE_A}#1" and q1.created_at == t0
    assert q2.offer_id == f"{TITLE_A}#2" and q2.created_at == t2


@pytest.mark.asyncio
async def test_d_episode_older_than_72h_filtered_by_age(monkeypatch: pytest.MonkeyPatch) -> None:
    """(г) Эпизод старше 72 ч отсекается фильтром возраста на основном пути.

    Скан по диапазону цен выключен явно: он добавляет офферы после фильтра возраста
    (cycle_orchestrator.py:354-360, 386-398), см. test_d2. Без этого результат зависел от .env.
    """
    _set_cfg(monkeypatch, AGE_FILTER_ENABLED=True, AGE_FILTER_HOURS=72.0, PRICE_RANGE_SCAN_ENABLED=False)
    t0 = WARMUP_END + 300
    stale_created = t0 - (73 * 3600)
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=stale_created)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])
    assert res["open_positions_count"] == 0
    assert res["closed_trades_count"] == 0


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_d2_price_range_scan_bypasses_age_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Находка 2026-12-06: скан по диапазону цен (по умолчанию включён) добавляет офферы
    после фильтра возраста, поэтому эпизод старше 72 ч покупается. Фиксирует поведение бота."""
    _set_cfg(
        monkeypatch,
        AGE_FILTER_ENABLED=True,
        AGE_FILTER_HOURS=72.0,
        PRICE_RANGE_SCAN_ENABLED=True,
        PRICE_RANGE_CYCLE_INTERVAL=1,
        PRICE_RANGE_MIN_USD=0.5,
        PRICE_RANGE_MAX_USD=20.0,
    )
    t0 = WARMUP_END + 300
    stale_created = t0 - (73 * 3600)
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=stale_created)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])
    assert res["open_positions_count"] == 1


@pytest.mark.asyncio
async def test_e_warmup_period_zero_buys() -> None:
    """(д) Прогрев — 0 покупок."""
    t_warm = WARMUP_END - 600
    client = FakeDMarketClient(balance_provider=lambda: 1000.0, warmup_end_ts=WARMUP_END)
    q = _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t_warm)
    client.set_tick(t_warm, {TITLE_A: q})
    resp_items = await client.get_market_items_v2("a8db", title=TITLE_A)
    assert resp_items == {"items": [], "total": 0, "cursor": ""}
    resp_buy = await client.buy_items([{"offerId": q.offer_id}])
    assert resp_buy["status"] == "TxFailed"

    timeline = [(t_warm, {TITLE_A: q})]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])
    assert res["open_positions_count"] == 0


@pytest.mark.asyncio
async def test_s_normal_book_strong_demand_zero_buys_below_cost() -> None:
    """(s) Обычный стакан (ask >= bid) с сильным спросом -> 0 покупок: лучшая заявка ниже цены покупки."""
    t0 = WARMUP_END + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=5.00, bid=4.90, offer_id=f"{TITLE_A}#1", created_at=t0, ask_count=10, bid_count=200)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["open_positions_count"] == 0
    reasons = [r["reason"] for r in price_db.state_conn.execute("SELECT reason FROM decision_logs").fetchall()]
    assert "Market price below cost" in reasons


@pytest.mark.asyncio
async def test_t_inverted_book_below_fee_threshold_zero_buys() -> None:
    """(t) Перевёрнутый стакан ниже порога (bid = ask * 1.03) -> 0 покупок."""
    t0 = WARMUP_END + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.03, offer_id=f"{TITLE_A}#1", created_at=t0)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["open_positions_count"] == 0
    assert res["closed_trades_count"] == 0
