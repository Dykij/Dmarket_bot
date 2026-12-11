"""Tests for O4 fast-sleep equivalence, 20k/tick loop guard, and soft_halt_rejections."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backtest.fake_client import TickQuote
from backtest.metrics import build_report, render_markdown

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
WARMUP_END = 1791463800 + 4 * 300


def _equiv_worker_code(fast_sleep: bool, out_path: Path) -> str:
    return f"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

repo_root = Path({str(REPO_ROOT)!r})
sys.path.insert(0, str(repo_root))

from backtest.run_one import _install_dotenv_guards, build_isolated_env

_install_dotenv_guards()

with tempfile.TemporaryDirectory(prefix="bt4_equiv_") as tmp:
    work_dir = Path(tmp)
    data_dir = work_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "cs2_events.json").write_text("[]", encoding="utf-8")
    os.chdir(work_dir)
    isolated = build_isolated_env(work_dir, data_dir, mode="M1")
    for k in list(os.environ.keys()):
        if k not in isolated:
            os.environ.pop(k, None)
    os.environ.update(isolated)

    from backtest.engine import BacktestConfig, SleepTracker, run_backtest
    from backtest.fake_client import TickQuote

    titles = [f"AK-47 | Test Skin {{i}} (Field-Tested)" for i in range(5)]
    t0 = 1791463800
    warmup_end = t0 + 4 * 300
    timeline = []
    # 4 warmup ticks (< warmup_end) + 8 trading ticks (600s step -> 1h = 6 ticks)
    for idx in range(12):
        if idx < 4:
            ts = t0 + idx * 300
        else:
            ts = warmup_end + (idx - 4) * 600
        quotes = {{}}
        for ti, title in enumerate(titles):
            if idx == 4 and ti < 2:
                ask, bid = 1.00, 1.30
            elif idx >= 10:
                ask, bid = 1.40, 1.25
            else:
                ask, bid = 1.20, 1.10
            quotes[title] = TickQuote(
                title=title,
                best_ask=ask,
                best_bid=bid,
                ask_count=5,
                bid_count=5,
                offer_id=f"{{title}}#{{1 if idx < 10 else 2}}",
                created_at=ts,
            )
        timeline.append((ts, quotes))

    cfg = BacktestConfig(
        start_balance_usd=1000.0,
        warmup_end_ts=warmup_end,
        trade_lock_hours=1,
        price_history_recording_enabled=True,
        seasonal_timing_enabled=True,
        tracked_titles=titles,
        mode="M1",
    )
    tracker = SleepTracker(fast_sleep={fast_sleep!r}, max_calls_per_tick=20_000, repo_root=repo_root)
    tracker.install()
    try:
        res = asyncio.run(run_backtest(timeline, cfg, sleep_tracker=tracker))
    finally:
        tracker.uninstall()

    Path({str(out_path)!r}).write_text(json.dumps(res, sort_keys=True, indent=2), encoding="utf-8")
"""


def test_o4_fast_sleep_equivalence_byte_for_byte(tmp_path: Path) -> None:
    """(а) 5 titles x (4 warmup + 8 trading, 1h exit): real sleep vs fast sleep are byte-identical."""
    out_real = tmp_path / "real.json"
    out_fast = tmp_path / "fast.json"
    sub_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONHASHSEED": "0",
        "TZ": "Europe/Bucharest",
    }

    proc_real = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _equiv_worker_code(False, out_real)],
        cwd=str(REPO_ROOT),
        env=sub_env,
        capture_output=True,
        text=True,
    )
    assert proc_real.returncode == 0, proc_real.stderr

    proc_fast = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _equiv_worker_code(True, out_fast)],
        cwd=str(REPO_ROOT),
        env=sub_env,
        capture_output=True,
        text=True,
    )
    assert proc_fast.returncode == 0, proc_fast.stderr

    real_bytes = out_real.read_bytes()
    fast_bytes = out_fast.read_bytes()
    assert real_bytes == fast_bytes

    parsed = json.loads(fast_bytes.decode("utf-8"))
    assert len(parsed["buy_trades"]) >= 1
    assert parsed["closed_trades_count"] >= 1


def test_o4_sleep_loop_guard_stops_infinite_loop(tmp_path: Path) -> None:
    """(б) Infinite while True: await asyncio.sleep(1) triggers >20k/tick guard with non-zero exit."""
    code = f"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, {str(REPO_ROOT)!r})
from backtest.engine import SleepTracker

async def _looper():
    while True:
        await asyncio.sleep(1)

tracker = SleepTracker(fast_sleep=True, max_calls_per_tick=20_000, repo_root=Path({str(REPO_ROOT)!r}))
tracker.install()
tracker.begin_tick()
try:
    asyncio.run(_looper())
finally:
    tracker.uninstall()
"""
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "Sleep loop guard triggered" in proc.stderr
    assert "<string>:" in proc.stderr


@pytest.mark.asyncio
async def test_soft_halt_rejections_counted_and_zero_when_below_threshold() -> None:
    """(в) Buying at cost is not a drawdown: no SOFT HALT after a 2% buy, none after a 0.1% buy.

    Until 2026-12-10 case 1 expected a SOFT HALT: RiskManager equity was cash only, so a
    $20 buy from $1000 looked like a 2% drawdown (>= DynamicRiskManager 1.5%). Equity is now
    cash + inventory at cost (bt-v2 M0_43: the same bug blocked all 12315 buys at $43).
    The counter itself is covered by test_soft_halt_log_counter_counts_rejections.
    """
    from backtest.engine import BacktestConfig, run_backtest
    from src.db.price_history import price_db

    def _clear_db() -> None:
        for conn in (price_db.state_conn, price_db.history_conn):
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall():
                conn.execute(f"DELETE FROM {r[0]}")
            conn.commit()

    title_a = "AK-47 | Redline (Field-Tested)"
    title_b = "AWP | Asiimov (Field-Tested)"

    # Case 1: start_balance=1000.0, first buy $20.00 -> cash drops 2.0%, equity (cash +
    # inventory at cost) does not, so DynamicRiskManager must not reject the second buy
    _clear_db()
    t0 = WARMUP_END + 300
    t1 = t0 + 300
    tl_halt = [
        (t0, {title_a: TickQuote(title_a, 20.00, 26.00, 5, 5, f"{title_a}#1", t0)}),
        (t1, {title_b: TickQuote(title_b, 20.00, 26.00, 5, 5, f"{title_b}#1", t1)}),
    ]
    res_halt = await run_backtest(
        tl_halt,
        BacktestConfig(
            start_balance_usd=1000.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[title_a, title_b],
            capital_velocity_enabled=False,
        ),
    )
    assert res_halt["soft_halt_rejections"] == 0
    assert len(res_halt["buy_trades"]) == 2
    rep_halt = build_report(res_halt)
    assert rep_halt["soft_halt_rejections"] == res_halt["soft_halt_rejections"]
    assert f"Soft halt rejections: `{res_halt['soft_halt_rejections']}`" in render_markdown(rep_halt)

    # Case 2: start_balance=1000.0, first buy $1.00 -> cash drops 0.1% (< 1.5%), no SOFT HALT
    _clear_db()
    tl_ok = [
        (t0, {title_a: TickQuote(title_a, 1.00, 1.30, 5, 5, f"{title_a}#1", t0)}),
        (t1, {title_b: TickQuote(title_b, 1.00, 1.30, 5, 5, f"{title_b}#1", t1)}),
    ]
    res_ok = await run_backtest(
        tl_ok,
        BacktestConfig(
            start_balance_usd=1000.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[title_a, title_b],
            capital_velocity_enabled=False,
        ),
    )
    assert res_ok["soft_halt_rejections"] == 0
    rep_ok = build_report(res_ok)
    assert rep_ok["soft_halt_rejections"] == 0


def test_soft_halt_log_counter_counts_rejections() -> None:
    """_SoftHaltLogCounter counts only DynamicRiskManager SOFT HALT rejections."""
    import logging

    from backtest.engine import _SoftHaltLogCounter

    counter = _SoftHaltLogCounter()
    log = logging.getLogger("test_soft_halt_counter")
    log.propagate = False
    log.addHandler(counter)
    try:
        log.warning("SOFT HALT ACTIVE (Drawdown: 2.00%). Rejecting BUY order.")
        log.warning("SOFT HALT ACTIVE (Drawdown: 3.00%). Rejecting BUY order.")
        log.warning("unrelated warning")
    finally:
        log.removeHandler(counter)
    assert counter.count == 2
    rep = build_report({"soft_halt_rejections": counter.count})
    assert "Soft halt rejections: `2`" in render_markdown(rep)


@pytest.mark.asyncio
async def test_small_balance_reserve_is_not_a_drawdown() -> None:
    """bt-v2 M0_43 regression: $43 start, $5 reserve, no trades -> the buy is not blocked.

    Before 2026-12-10 the execution step passed cash net of BALANCE_RESERVE_USD ($38) as
    equity against a $43 peak: (43-38)/43 = 11.6% >= soft halt 5%, every buy blocked.
    """
    from backtest.engine import BacktestConfig, run_backtest
    from src.db.price_history import price_db

    for conn in (price_db.state_conn, price_db.history_conn):
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall():
            conn.execute(f"DELETE FROM {r[0]}")
        conn.commit()

    title = "AK-47 | Redline (Field-Tested)"
    t0 = WARMUP_END + 300
    res = await run_backtest(
        [(t0, {title: TickQuote(title, 1.00, 1.30, 5, 5, f"{title}#1", t0)})],
        BacktestConfig(
            start_balance_usd=43.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[title],
            capital_velocity_enabled=False,
        ),
    )
    assert len(res["buy_trades"]) == 1
    assert "pre_trade_block" not in res["risk_event_types"]
    assert res["risk_block_reasons"] == {}
    rep = build_report(res)
    assert "- Pre-trade block reasons: `none`" in render_markdown(rep)


@pytest.mark.asyncio
async def test_real_loss_over_soft_halt_blocks_next_buy() -> None:
    """End-to-end counterpart of the reserve regression: a realised loss > 5% of the
    peak still trips the soft halt and blocks the next buy (the fix only removed the
    false drawdown, not the real one). $3.00 stays under the $5 price cap at $43."""
    from backtest.engine import BacktestConfig, run_backtest
    from src.db.price_history import price_db

    for conn in (price_db.state_conn, price_db.history_conn):
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall():
            conn.execute(f"DELETE FROM {r[0]}")
        conn.commit()

    a = "AK-47 | Redline (Field-Tested)"
    b = "MAC-10 | Neon Rider (Field-Tested)"
    t0 = WARMUP_END + 300
    t_exit = t0 + 168 * 3600
    t_next = t_exit + 300
    res = await run_backtest(
        [
            (t0, {a: TickQuote(a, 3.00, 3.90, 5, 5, f"{a}#1", t0)}),
            (t_exit, {a: TickQuote(a, 0.70, 0.60, 5, 5, f"{a}#2", t_exit)}),
            (t_next, {b: TickQuote(b, 1.00, 1.30, 5, 5, f"{b}#1", t_next)}),
        ],
        BacktestConfig(
            start_balance_usd=43.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[a, b],
            capital_velocity_enabled=False,
        ),
    )
    assert [t["title"] for t in res["buy_trades"]] == [a]
    assert res["closed_trades_count"] == 1
    assert res["closed_trades"][0]["pnl"] < -0.05 * 43.0
    assert res["final_equity_usd"] == pytest.approx(43.0 - 3.00 + 0.60 - res["closed_trades"][0]["fee"])
    assert res["max_drawdown"] > 0.05
    # the candidate-stage risk gate (filter.py) rejects b before execution
    assert res["decision_skip_reasons"].get("Risk blocked", 0) >= 1
    details = [
        r[0] for r in price_db.state_conn.execute(
            "SELECT details FROM decision_logs WHERE reason = 'Risk blocked' AND hash_name = ?", (b,)
        ).fetchall()
    ]
    assert details and all(d.startswith("Soft-halt active") for d in details)


def test_cash_balance_charges_listed_and_sold_rows() -> None:
    """D8 cash: every bought row is charged (idle, listed, sold); sold adds net proceeds."""
    from backtest.engine import _compute_cash_balance
    from src.db.price_history import price_db

    conn = price_db.state_conn
    conn.execute("DELETE FROM virtual_inventory")
    conn.commit()
    for name, buy in (("idle", 1.0), ("listed", 2.0), ("sold", 3.0)):
        price_db.add_virtual_item(hash_name=name, buy_price=buy, trade_lock_hours=0)
    with conn:
        conn.execute("UPDATE virtual_inventory SET status='listed', sell_price=2.5 WHERE hash_name='listed'")
        conn.execute("UPDATE virtual_inventory SET status='sold', sell_price=2.0, fee_paid=0.1 WHERE hash_name='sold'")

    # 43 - (1 + 2 + 3) + (2.0 - 0.1); the listed row's asking price is not cash yet
    assert _compute_cash_balance(43.0) == pytest.approx(38.9)


def test_held_positions_match_rows_charged_but_not_credited() -> None:
    """Equity mark covers every row cash charged and not yet credited: idle, listed,
    selling, phantom; not sold (credited) and not failed (never charged)."""
    from backtest.engine import _held_positions
    from src.db.price_history import price_db

    conn = price_db.state_conn
    conn.execute("DELETE FROM virtual_inventory")
    conn.commit()
    statuses = ("idle", "listed", "selling", "phantom", "sold", "failed")
    for st in statuses:
        price_db.add_virtual_item(hash_name=st, buy_price=1.0, trade_lock_hours=0)
    with conn:
        for st in statuses[1:]:
            conn.execute("UPDATE virtual_inventory SET status=? WHERE hash_name=?", (st, st))

    assert sorted(str(r["hash_name"]) for r in _held_positions()) == ["idle", "listed", "phantom", "selling"]


def test_risk_block_reasons_survive_colon_in_title() -> None:
    """Reason is cut after " @ $<price>: " (execution.py format), not after the first ": "."""
    from backtest.engine import _collect_risk_block_reasons
    from src.db.price_history import price_db

    conn = price_db.state_conn
    conn.execute("DELETE FROM risk_events")
    conn.commit()
    reason = "Soft-halt active (drawdown 11.6%); limit 5%"
    for title, price in (("Sticker | Team: Liquid", 0.6), ("AK-47 | Redline (Field-Tested)", 3.25)):
        price_db.record_risk_event("pre_trade_block", "warning", f"{title} @ ${price:.2f}: {reason}")
    price_db.record_risk_event("pre_trade_block", "warning", "no price prefix")

    assert _collect_risk_block_reasons() == {
        "Soft-halt active (drawdown N%); limit N%": 2,
        "no price prefix": 1,
    }
