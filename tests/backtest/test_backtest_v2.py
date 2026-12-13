"""Synthetic tests for backtest v2 (§7 a-w)."""

from __future__ import annotations

import csv
import gzip
import json
import logging
import os
import socket
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from backtest.fake_client import FakeDMarketClient, TickQuote
from backtest.run_one import build_isolated_env
from backtest.snapshots import DEFAULT_MIN_RUN_ID, load_snapshots_from_dir
import src.config as cfg_mod
from src.db.price_history import price_db
from src.utils.fee_utils import get_sell_fee_rate

logger = logging.getLogger("BacktestTests")

WARMUP_END = 1792673400
TITLE_A = "AK-47 | Slate (Minimal Wear)"
TITLE_B = "AK-47 | Ice Coaled (Minimal Wear)"


@pytest.fixture(autouse=True)
def _clean_price_db_tables() -> Any:
    """Ensure clean SQLite state and restore Config attributes between tests."""
    for conn in (price_db.state_conn, price_db.history_conn):
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        for table in tables:
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
    overrides = {
        "LOW_FEE_ITEMS_SCAN_ENABLED": False,
        "CVD_ENABLED": False,
        "VWAP_FILTER_ENABLED": False,
        "VPIN_ENABLED": False,
        "MAX_PRICE_USD": 20.0,
        "MIN_PRICE_USD": 0.5,
        "MAX_SNIPING_PRICE_FLOOR": 10.0,
        "BALANCE_RESERVE_USD": 0.0,
        "MAX_DAILY_TRADES": 100,
    }
    saved: list[tuple[Any, dict[str, Any]]] = []
    seen_ids: set[int] = set()
    for mod in (cfg_mod,):
        c = mod.Config
        if id(c) not in seen_ids:
            seen_ids.add(id(c))
            saved.append((c, {k: getattr(c, k) for k in overrides}))
            for k, v in overrides.items():
                setattr(c, k, v)
    try:
        yield
    finally:
        for c, snap in saved:
            for k, v in snap.items():
                setattr(c, k, v)


def _write_snap_gz(
    directory: Path,
    filename: str,
    rows: list[tuple[int, str, float, float, int, int]],
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["tick_ts", "recv_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"])
        for tick_ts, name, ask, bid, ask_cnt, bid_cnt in rows:
            writer.writerow([tick_ts, f"{tick_ts}.001", name, ask, bid, ask_cnt, bid_cnt])
    return path


def _write_ticks_gz(
    directory: Path,
    filename: str,
    rows: list[tuple[int, str]],
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["tick_ts", "start_ts", "dur_s", "expected", "returned", "chunks_ok", "chunks_failed", "status", "error"])
        for tick_ts, status in rows:
            writer.writerow([tick_ts, tick_ts, 1.0, 300, 300, 3, 0, status, ""])
    return path


def _quote(
    title: str,
    ask: float,
    bid: float,
    offer_id: str,
    created_at: int,
    ask_count: int = 10,
    bid_count: int = 200,
) -> TickQuote:
    return TickQuote(
        title=title,
        best_ask=ask,
        best_bid=bid,
        ask_count=ask_count,
        bid_count=bid_count,
        offer_id=offer_id,
        created_at=created_at,
    )


def _run_one_subprocess(
    repo_root: Path,
    work_dir: Path,
    snaps_dir: Path,
    out_json: Path,
    titles_json: Path,
    mode: str = "M0",
    start_balance: float = 1000.0,
) -> dict[str, Any]:
    data_dir = work_dir / "sub_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    clean_env = build_isolated_env(work_dir=work_dir, data_dir=data_dir, mode=mode)
    subprocess.check_call(
        [
            sys.executable,
            "-I",
            "-B",
            str(repo_root / "backtest" / "run_one.py"),
            "--snapshots-dir",
            str(snaps_dir),
            "--output-json",
            str(out_json),
            "--mode",
            mode,
            "--start-balance",
            str(start_balance),
            "--min-run-id",
            str(DEFAULT_MIN_RUN_ID),
            "--titles-json",
            str(titles_json),
        ],
        env=clean_env,
    )
    return json.loads(out_json.read_text(encoding="utf-8"))


def _run_bt(timeline: list[tuple[int, dict[str, TickQuote]]], **cfg_kwargs: Any) -> Any:
    from backtest.engine import BacktestConfig, run_backtest

    return run_backtest(timeline, BacktestConfig(**cfg_kwargs))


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


@pytest.fixture()
def _disable_capital_velocity() -> Any:
    """Disable CAPITAL_VELOCITY_ENABLED for tests isolating episode/saturation gates; restored after test."""
    orig = cfg_mod.Config.CAPITAL_VELOCITY_ENABLED
    cfg_mod.Config.CAPITAL_VELOCITY_ENABLED = False
    try:
        yield
    finally:
        cfg_mod.Config.CAPITAL_VELOCITY_ENABLED = orig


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


def _set_cfg(monkeypatch: pytest.MonkeyPatch, **values: Any) -> None:
    """Set Config attrs on src.config and cycle_orchestrator instances (independent of .env)."""
    from src.core.target_sniping import cycle_orchestrator as orch_mod

    targets = {id(cfg_mod.Config): cfg_mod.Config, id(orch_mod.Config): orch_mod.Config}
    for cfg in targets.values():
        for key, val in values.items():
            monkeypatch.setattr(cfg, key, val)


@pytest.mark.asyncio
async def test_d_episode_older_than_72h_filtered_by_age(monkeypatch: pytest.MonkeyPatch) -> None:
    """(г) Эпизод старше 72 ч отсекается фильтром возраста на основном пути.

    Скан по диапазону цен выключен явно: он добавляет офферы после фильтра возраста
    (cycle_orchestrator.py:255-261, 288-299), см. test_d2. Без этого результат зависел от .env.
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


@pytest.mark.asyncio
async def test_j_inventory_sync_noop_in_dry_run() -> None:
    """(к) При DRY_RUN=True _sync_inventory_statuses не вызывает клиента и не меняет инвентарь."""
    price_db.add_virtual_item(TITLE_A, 1.00, trade_lock_hours=168)
    before = price_db.get_virtual_inventory(status="idle", only_unlocked=False)
    assert len(before) == 1

    client = FakeDMarketClient(balance_provider=lambda: 999.0, warmup_end_ts=WARMUP_END)
    from src.core.target_sniping.core import SnipingLoop

    loop = SnipingLoop(client=client)
    assert cfg_mod.Config.DRY_RUN is True
    await loop._sync_inventory_statuses("a8db")

    assert "get_user_inventory_detailed" not in client.call_counts
    assert "get_transaction_history" not in client.call_counts
    assert client.unknown_calls == []
    after = price_db.get_virtual_inventory(status="idle", only_unlocked=False)
    assert len(after) == 1
    assert after[0]["hash_name"] == TITLE_A


@pytest.mark.asyncio
async def test_k_notifier_stub_called_and_zero_network_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    """(л) Заглушка уведомлений вызвана, сеть — 0 попыток (network_attempts и socket.connect)."""
    socket_calls: list[Any] = []

    def _blocked_connect(self: Any, address: Any) -> None:
        socket_calls.append(address)
        raise AssertionError(f"Unexpected socket.connect to {address}")

    monkeypatch.setattr(socket.socket, "connect", _blocked_connect)

    t0 = WARMUP_END + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["notifier_calls"] >= 1
    assert res["network_attempts"] == 0
    assert socket_calls == []


@pytest.mark.asyncio
async def test_l_unknown_calls_empty_after_full_buy_and_sell_cycle() -> None:
    """(м) unknown_calls пуст после полного цикла с покупкой и продажей."""
    t0 = WARMUP_END + 300
    t1 = t0 + 168 * 3600
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
        (t1, {TITLE_A: _quote(TITLE_A, ask=1.30, bid=1.20, offer_id=f"{TITLE_A}#2", created_at=t1)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["unknown_calls"] == []
    assert res["closed_trades_count"] == 1


def test_m_event_calendar_loaded_from_copy_and_empty_when_cleared(tmp_path: Path) -> None:
    """(н) Календарь: N событий загружено при копии файла и 0 при []."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    events_src = repo_root / "data" / "cs2_events.json"
    expected_count = len(json.loads(events_src.read_text(encoding="utf-8")))
    assert expected_count > 0

    def _query_events_count(data_dir: Path) -> int:
        code = (
            "import os, sys; "
            f"os.environ['DMARKET_DATA_DIR'] = {str(data_dir)!r}; "
            f"sys.path.insert(0, {str(repo_root)!r}); "
            "from src.core.event_shield import event_shield; "
            "print(len(event_shield.events))"
        )
        out = subprocess.check_output([sys.executable, "-I", "-B", "-c", code], text=True)
        return int(out.strip())

    dir_copy = tmp_path / "copy"
    dir_copy.mkdir()
    (dir_copy / "cs2_events.json").write_text(events_src.read_text(encoding="utf-8"), encoding="utf-8")
    assert _query_events_count(dir_copy) == expected_count

    dir_empty = tmp_path / "empty"
    dir_empty.mkdir()
    (dir_empty / "cs2_events.json").write_text("[]", encoding="utf-8")
    assert _query_events_count(dir_empty) == 0


def test_n_two_isolated_run_one_processes_identical_json(tmp_path: Path) -> None:
    """(о) Два прогона run_one в отдельных процессах на одной синтетике дают байт-в-байт одинаковый JSON."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    snaps_dir = tmp_path / "snaps"
    t0 = WARMUP_END + 300
    t1 = t0 + 168 * 3600
    _write_snap_gz(
        snaps_dir,
        f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [
            (t0, TITLE_A, 1.00, 1.50, 10, 200),
            (t1, TITLE_A, 1.30, 1.20, 10, 200),
        ],
    )
    _write_ticks_gz(
        snaps_dir,
        f"ticks_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [(t0, "ok"), (t1, "ok")],
    )
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A]), encoding="utf-8")

    out1 = tmp_path / "run1.json"
    out2 = tmp_path / "run2.json"
    res1 = _run_one_subprocess(repo_root, tmp_path / "w1", snaps_dir, out1, titles_json, mode="M0")
    _run_one_subprocess(repo_root, tmp_path / "w2", snaps_dir, out2, titles_json, mode="M0")

    assert out1.read_bytes() == out2.read_bytes()
    assert res1["closed_trades_count"] == 1


def test_o_no_files_outside_temp_dir_and_data_readonly(tmp_path: Path) -> None:
    """(п) После прогона нет новых файлов вне временного каталога и data/ остаётся dr-xr-xr-x."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    data_dir = repo_root / "data"
    data_mode = stat.S_IMODE(data_dir.stat().st_mode)
    data_mtime_before = data_dir.stat().st_mtime_ns

    status_before = subprocess.check_output(
        ["/usr/bin/git", "status", "--porcelain"],
        cwd=str(repo_root),
        text=True,
    )

    snaps_dir = tmp_path / "snaps"
    t0 = WARMUP_END + 300
    _write_snap_gz(
        snaps_dir,
        f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [(t0 - 600, TITLE_A, 1.00, 1.05, 5, 5), (t0, TITLE_A, 1.00, 1.25, 5, 5)],
    )
    _write_ticks_gz(
        snaps_dir,
        f"ticks_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [(t0 - 600, "ok"), (t0, "ok")],
    )
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A]), encoding="utf-8")
    out_json = tmp_path / "out.json"
    _run_one_subprocess(repo_root, tmp_path / "work", snaps_dir, out_json, titles_json, mode="M0")
    assert out_json.exists()

    status_after = subprocess.check_output(
        ["/usr/bin/git", "status", "--porcelain"],
        cwd=str(repo_root),
        text=True,
    )
    assert status_after == status_before
    assert stat.S_IMODE(data_dir.stat().st_mode) == data_mode
    assert data_dir.stat().st_mtime_ns == data_mtime_before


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


@pytest.mark.asyncio
async def test_s_normal_book_strong_demand_zero_buys_spread_too_thin() -> None:
    """(s) Обычный стакан (ask >= bid) с сильным спросом -> 0 покупок, причина 'Spread too thin for fee'."""
    t0 = WARMUP_END + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=5.00, bid=4.90, offer_id=f"{TITLE_A}#1", created_at=t0, ask_count=10, bid_count=200)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["open_positions_count"] == 0
    reasons = [r["reason"] for r in price_db.state_conn.execute("SELECT reason FROM decision_logs").fetchall()]
    assert "Spread too thin for fee" in reasons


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


@pytest.mark.asyncio
async def test_u_scenario_engine_remains_normal_after_run() -> None:
    """(u) scenario_event == 'normal' и scenario_modifier == 1.0 после прогона."""
    t0 = WARMUP_END + 300
    timeline = [
        (t0, {TITLE_A: _quote(TITLE_A, ask=1.00, bid=1.15, offer_id=f"{TITLE_A}#1", created_at=t0)}),
    ]
    res = await _run_bt(timeline, start_balance_usd=1000.0, warmup_end_ts=WARMUP_END, tracked_titles=[TITLE_A])

    assert res["scenario_event"] == "normal"
    assert res["scenario_modifier"] == pytest.approx(1.0)


def test_v_run_one_dotenv_isolated_and_no_secret_env_names(tmp_path: Path) -> None:
    """(v) В процессе run_one: dotenv_calls >= 1, env_secret_names_present == [], run_one очищает грязное окружение."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    snaps_dir = tmp_path / "snaps"
    t0 = WARMUP_END + 300
    _write_snap_gz(
        snaps_dir,
        f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [(t0, TITLE_A, 1.00, 1.15, 10, 200)],
    )
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A]), encoding="utf-8")

    # Launch run_one.py directly with a dirty env containing a dummy secret key to prove run_one strips it itself
    out_json = tmp_path / "res.json"
    dirty_env = {**os.environ, "DMARKET_SECRET_KEY": "dummy_secret_value"}
    subprocess.check_call(
        [
            sys.executable,
            "-I",
            "-B",
            str(repo_root / "backtest" / "run_one.py"),
            "--snapshots-dir",
            str(snaps_dir),
            "--output-json",
            str(out_json),
            "--mode",
            "M0",
            "--start-balance",
            "1000.0",
            "--min-run-id",
            str(DEFAULT_MIN_RUN_ID),
            "--titles-json",
            str(titles_json),
        ],
        env=dirty_env,
    )
    res = json.loads(out_json.read_text(encoding="utf-8"))
    assert res["dotenv_calls"] >= 1
    assert res["env_secret_names_present"] == []
    assert "DMARKET_SECRET_KEY" not in build_isolated_env(tmp_path, tmp_path, base_env=dirty_env)


def test_w_events_loaded_in_full_run_one_m1_vs_m1_e3(tmp_path: Path) -> None:
    """(w) events_loaded == N при копии календаря (M1) и 0 при [] (M1-E3) в полном прогоне run_one."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    events_src = repo_root / "data" / "cs2_events.json"
    expected_count = len(json.loads(events_src.read_text(encoding="utf-8")))
    assert expected_count > 0

    snaps_dir = tmp_path / "snaps"
    t0 = WARMUP_END + 300
    _write_snap_gz(
        snaps_dir,
        f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [(t0, TITLE_A, 1.00, 1.15, 10, 200)],
    )
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A]), encoding="utf-8")

    res_m1 = _run_one_subprocess(repo_root, tmp_path / "w_m1", snaps_dir, tmp_path / "m1.json", titles_json, mode="M1")
    res_e3 = _run_one_subprocess(repo_root, tmp_path / "w_e3", snaps_dir, tmp_path / "e3.json", titles_json, mode="M1-E3")

    assert res_m1["events_loaded"] == expected_count
    assert res_e3["events_loaded"] == 0


@pytest.mark.asyncio
async def test_x_capital_velocity_blocks_second_buy_with_default_config(caplog: pytest.LogCaptureFixture) -> None:
    """(x) При настройках по умолчанию (баланс 1000) второй эпизод после первой покупки блокируется скоростью оборота."""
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
        )

    assert res["open_positions_count"] == 1
    assert res["velocity_skips"] == 1
    assert "[VELOCITY] 0.00x < 0.5x. Skipping." in caplog.text
