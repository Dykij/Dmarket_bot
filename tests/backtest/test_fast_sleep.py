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
    """(в) soft_halt_rejections > 0 when drawdown >= 1.5%, and == 0 when below threshold."""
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

    # Case 1: start_balance=1000.0, first buy $20.00 -> cash drops 2.0% (>= 1.5% and < 5.0%),
    # so pre_trade_check passes and DynamicRiskManager rejects second buy with SOFT HALT ACTIVE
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
    assert res_halt["soft_halt_rejections"] >= 1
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
