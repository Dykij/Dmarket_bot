"""Unit tests for backtest §6 metrics, bootstrap, open positions, and run_one CLI."""

from __future__ import annotations

import csv
import gzip
import json
import subprocess
import sys
from pathlib import Path

import pytest

from backtest.fake_client import TickQuote
from backtest.metrics import (
    build_report,
    cluster_bootstrap_pnl,
    compute_hold_stats,
    compute_inversion_metrics,
    compute_mode_deltas,
    compute_pnl_grid,
    render_markdown,
)
from backtest.run_one import build_isolated_env
from backtest.snapshots import DEFAULT_MIN_RUN_ID

WARMUP_END = 1792673400
TITLE_A = "AK-47 | Slate (Minimal Wear)"
TITLE_B = "AK-47 | Ice Coaled (Minimal Wear)"


def test_pnl_grid_hand_calculated_two_trades() -> None:
    """Manual P&L grid on 2 closed trades across f in {0.02, 0.05, 0.07, 0.10} x (bid, ask).

    Trade 1: buy=1.00, sell_price(bid)=1.20, ask_at_exit=1.30
    Trade 2: buy=2.00, sell_price(bid)=2.00, ask_at_exit=2.20
    At f=0.05, bid:
      pnl1 = 1.20 * 0.95 - 1.00 = 1.14 - 1.00 = +0.14
      pnl2 = 2.00 * 0.95 - 2.00 = 1.90 - 2.00 = -0.10
      sum = +0.04, mean = +0.02, win_share = 0.5
    At f=0.10, ask:
      pnl1 = 1.30 * 0.90 - 1.00 = 1.17 - 1.00 = +0.17
      pnl2 = 2.20 * 0.90 - 2.00 = 1.98 - 2.00 = -0.02
      sum = +0.15, mean = +0.075, win_share = 0.5
    """
    trades = [
        {"title": TITLE_A, "buy_price": 1.00, "sell_price": 1.20, "ask_at_exit": 1.30},
        {"title": TITLE_B, "buy_price": 2.00, "sell_price": 2.00, "ask_at_exit": 2.20},
    ]
    grid = compute_pnl_grid(trades, is_closed=True)

    c05_bid = grid["0.05"]["bid"]
    assert c05_bid["count"] == 2
    assert c05_bid["sum_pnl"] == pytest.approx(0.04)
    assert c05_bid["mean_pnl"] == pytest.approx(0.02)
    assert c05_bid["win_share"] == pytest.approx(0.5)

    c10_ask = grid["0.10"]["ask"]
    assert c10_ask["sum_pnl"] == pytest.approx(0.15)
    assert c10_ask["mean_pnl"] == pytest.approx(0.075)
    assert c10_ask["win_share"] == pytest.approx(0.5)

    # At f=0.07, bid: (1.20*0.93 - 1.00) + (2.00*0.93 - 2.00) = 0.116 + (-0.14) = -0.024
    c07_bid = grid["0.07"]["bid"]
    assert c07_bid["sum_pnl"] == pytest.approx(-0.024)
    assert c07_bid["win_share"] == pytest.approx(0.5)


def test_percentiles_linear_known_set() -> None:
    """Linear percentiles on 5 trades with pnl = [1.0, 2.0, 3.0, 4.0, 5.0] at f=0.02? Use f=0.00?
    Using buy=0.0 and sell_price = x / 0.98 at f=0.02 gives exact pnls [1.0, 2.0, 3.0, 4.0, 5.0]:
    - median (50th) = 3.0
    - p10 (0.1 * 4 = index 0.4) = 1.0 + 0.4 * (2.0 - 1.0) = 1.4
    - p90 (0.9 * 4 = index 3.6) = 4.0 + 0.6 * (5.0 - 4.0) = 4.6
    """
    trades = [
        {"title": TITLE_A, "buy_price": 0.0, "sell_price": v / 0.98, "ask_at_exit": v / 0.98}
        for v in (1.0, 2.0, 3.0, 4.0, 5.0)
    ]
    grid = compute_pnl_grid(trades, is_closed=True)
    cell = grid["0.02"]["bid"]
    assert cell["median_pnl"] == pytest.approx(3.0)
    assert cell["p10_pnl"] == pytest.approx(1.4)
    assert cell["p90_pnl"] == pytest.approx(4.6)


def test_cluster_bootstrap_reproducible_and_degenerate_cases() -> None:
    """Bootstrap: same seed -> identical; 1 title -> point CI; 2 titles -> CI in [min, max]."""
    single = [
        {"title": TITLE_A, "buy_price": 1.00, "sell_price": 1.20, "ask_at_exit": 1.30},
        {"title": TITLE_A, "buy_price": 1.00, "sell_price": 1.40, "ask_at_exit": 1.50},
    ]
    # Single cluster mean at f=0.05 bid: ((1.2*0.95-1) + (1.4*0.95-1))/2 = (0.14 + 0.33)/2 = 0.235
    b1 = cluster_bootstrap_pnl(single, fee=0.05, exit_mode="bid", n_boot=10000, seed=20261205)
    assert b1["clusters"] == 1
    assert b1["mean"] == pytest.approx(0.235)
    assert b1["ci_low"] == pytest.approx(0.235)
    assert b1["ci_high"] == pytest.approx(0.235)

    two = [
        {"title": TITLE_A, "buy_price": 1.00, "sell_price": 1.20, "ask_at_exit": 1.30},  # +0.14
        {"title": TITLE_B, "buy_price": 1.00, "sell_price": 1.00, "ask_at_exit": 1.10},  # -0.05
    ]
    b2_a = cluster_bootstrap_pnl(two, fee=0.05, exit_mode="bid", n_boot=10000, seed=20261205)
    b2_b = cluster_bootstrap_pnl(two, fee=0.05, exit_mode="bid", n_boot=10000, seed=20261205)
    assert b2_a == b2_b
    assert -0.05 <= b2_a["ci_low"] <= b2_a["mean"] <= b2_a["ci_high"] <= 0.14

    # Unequal cluster sizes: 10 trades in TITLE_A (+0.14 each) and 1 trade in TITLE_B (-0.05)
    # Cluster bootstrap can draw [TITLE_B, TITLE_B] with prob 0.25 -> ci_low == -0.05 (unlike trade-level bootstrap)
    unequal = [
        *[{"title": TITLE_A, "buy_price": 1.00, "sell_price": 1.20, "ask_at_exit": 1.30} for _ in range(10)],
        {"title": TITLE_B, "buy_price": 1.00, "sell_price": 1.00, "ask_at_exit": 1.10},
    ]
    b_uneq = cluster_bootstrap_pnl(unequal, fee=0.05, exit_mode="bid", n_boot=10000, seed=20261205)
    assert b_uneq["clusters"] == 2
    assert b_uneq["ci_low"] == pytest.approx(-0.05)


def test_mode_deltas_hand_calculated() -> None:
    """Manual mode deltas M1-M0, M1-E3-M1, M1-S0-M1."""
    # M0: 1 trade, sell=1.20, buy=1.00 (pnl=+0.14 at 5% bid), velocity_skips=2
    # M1: 2 trades, +0.14 and +0.33 -> sum=+0.47, velocity_skips=1
    # M1-E3: 1 trade, +0.14, velocity_skips=0
    # M1-S0: 0 trades, 0.0, velocity_skips=3
    t14 = {"title": TITLE_A, "buy_price": 1.00, "sell_price": 1.20, "ask_at_exit": 1.30}
    t33 = {"title": TITLE_B, "buy_price": 1.00, "sell_price": 1.40, "ask_at_exit": 1.50}
    runs = {
        "M0": {"closed_trades": [t14], "closed_trades_count": 1, "buy_trades": [1], "velocity_skips": 2},
        "M1": {"closed_trades": [t14, t33], "closed_trades_count": 2, "buy_trades": [1, 2], "velocity_skips": 1},
        "M1-E3": {"closed_trades": [t14], "closed_trades_count": 1, "buy_trades": [1], "velocity_skips": 0},
        "M1-S0": {"closed_trades": [], "closed_trades_count": 0, "buy_trades": [], "velocity_skips": 3},
    }
    deltas = compute_mode_deltas(runs)
    assert deltas["M1-M0"]["delta_sum_pnl_f05_bid"] == pytest.approx(0.33)
    assert deltas["M1-M0"]["delta_closed_trades"] == 1
    assert deltas["M1-M0"]["delta_velocity_skips"] == -1
    assert deltas["M1-E3-M1"]["delta_sum_pnl_f05_bid"] == pytest.approx(-0.33)
    assert deltas["M1-S0-M1"]["delta_sum_pnl_f05_bid"] == pytest.approx(-0.47)

    with pytest.raises(ValueError, match="Mismatched start_balance_usd"):
        compute_mode_deltas({
            "M0": {"start_balance_usd": 100.0, "closed_trades": []},
            "M1": {"start_balance_usd": 500.0, "closed_trades": []},
        })


def test_hold_stats_and_inversion_metrics_hand_calculated() -> None:
    """Direct checks for compute_hold_stats and compute_inversion_metrics."""
    hs = compute_hold_stats([
        {"hold_seconds": 100},
        {"hold_seconds": 200},
        {"hold_seconds": 300},
        {"hold_seconds": 400},
        {"hold_seconds": 500},
    ])
    assert hs["count"] == 5
    assert hs["median_seconds"] == pytest.approx(300.0)
    assert hs["p10_seconds"] == pytest.approx(140.0)
    assert hs["p90_seconds"] == pytest.approx(460.0)

    inv = compute_inversion_metrics({
        "title_inversion_share": {TITLE_A: 0.20, TITLE_B: 0.19},
        "buy_trades": [
            {"title": TITLE_A, "inverted": True},
            {"title": TITLE_B, "inverted": False},
        ],
    })
    assert inv["unreliable_bid_titles"] == [TITLE_A]
    assert inv["unreliable_bid_titles_count"] == 1
    assert inv["buy_inverted_share"] == pytest.approx(0.5)
    assert inv["buy_unreliable_bid_share"] == pytest.approx(0.5)


@pytest.mark.usefixtures("fee_5pct")
@pytest.mark.asyncio
async def test_open_positions_at_end_valued_by_last_valid_tick_and_missing_flag() -> None:
    """Open position at window end is valued by last valid tick; if none, no_valid_tick=True."""
    from backtest.engine import BacktestConfig, run_backtest
    from src.db.price_history import price_db

    for conn in (price_db.state_conn, price_db.history_conn):
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            conn.execute(f"DELETE FROM {r[0]}")
        conn.commit()

    t0 = WARMUP_END + 300
    t1 = t0 + 300
    # TITLE_A bought at t0 (inverted), then valid tick at t1 (bid=1.10, ask=1.20)
    # TITLE_B bought at t1 (inverted, no valid tick ever) -> no_valid_tick=True
    timeline = [
        (
            t0,
            {
                TITLE_A: TickQuote(TITLE_A, 1.00, 1.15, 10, 200, f"{TITLE_A}#1", t0),
            },
        ),
        (
            t1,
            {
                TITLE_A: TickQuote(TITLE_A, 1.20, 1.10, 10, 200, f"{TITLE_A}#2", t1),
                TITLE_B: TickQuote(TITLE_B, 1.00, 1.15, 10, 200, f"{TITLE_B}#1", t1),
            },
        ),
    ]
    cfg = BacktestConfig(
        start_balance_usd=1000.0,
        warmup_end_ts=WARMUP_END,
        tracked_titles=[TITLE_A, TITLE_B],
        capital_velocity_enabled=False,
    )
    res = await run_backtest(timeline, cfg)
    by_title = {p["title"]: p for p in res["open_positions"]}
    assert by_title[TITLE_A]["no_valid_tick"] is False
    assert by_title[TITLE_A]["bid"] == pytest.approx(1.10)
    assert by_title[TITLE_A]["ask"] == pytest.approx(1.20)
    assert by_title[TITLE_A]["tick_ts"] == t1

    assert by_title[TITLE_B]["no_valid_tick"] is True
    assert by_title[TITLE_B]["bid"] is None
    assert by_title[TITLE_B]["ask"] is None

    rep = build_report(res)
    assert rep["open_pnl_grid"]["0.05"]["bid"]["count"] == 1
    assert rep["open_pnl_grid"]["0.05"]["bid"]["unvalued_count"] == 1
    # TITLE_A: buy=1.00, last valid bid=1.10, ask=1.20 -> at f=0.05: bid pnl=1.10*0.95-1.00=0.045, ask pnl=1.20*0.95-1.00=0.14
    assert rep["open_pnl_grid"]["0.05"]["bid"]["sum_pnl"] == pytest.approx(0.045)
    assert rep["open_pnl_grid"]["0.05"]["ask"]["sum_pnl"] == pytest.approx(0.14)
    md1 = render_markdown(rep)
    md2 = render_markdown(rep)
    assert md1 == md2


def test_run_one_missing_required_arg_exits_nonzero() -> None:
    """run_one.py without required arguments exits with non-zero code."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(repo_root / "backtest" / "run_one.py")],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0


def test_run_one_m1_s0_applied_config_and_metadata_fields(tmp_path: Path) -> None:
    """run_one.py in M1-S0 reports applied_config, python_version, tz, sha256, and title_inversion_share."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    snaps_dir = tmp_path / "snaps"
    snaps_dir.mkdir()
    t0 = WARMUP_END + 300
    t1 = t0 + 300
    snap_path = snaps_dir / f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz"
    with gzip.open(snap_path, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tick_ts", "recv_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"])
        w.writerow([t0, f"{t0}.001", TITLE_A, 1.00, 1.15, 10, 200])  # inverted
        w.writerow([t1, f"{t1}.001", TITLE_A, 1.20, 1.10, 10, 200])  # normal
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A]), encoding="utf-8")
    out_json = tmp_path / "out.json"

    work_dir = tmp_path / "work"
    data_dir = work_dir / "data"
    data_dir.mkdir(parents=True)
    clean_env = build_isolated_env(work_dir, data_dir, mode="M1-S0")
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
            "M1-S0",
            "--start-balance",
            "1000.0",
            "--min-run-id",
            str(DEFAULT_MIN_RUN_ID),
            "--titles-json",
            str(titles_json),
        ],
        env=clean_env,
    )
    res = json.loads(out_json.read_text(encoding="utf-8"))
    ac = res["applied_config"]
    assert ac["DRY_RUN"] is True
    assert ac["SEASONAL_TIMING_ENABLED"] is False
    assert ac["PRICE_HISTORY_RECORDING_ENABLED"] is True
    assert res["tz"] == "Europe/Bucharest"
    assert res["tracked_titles_count"] == 1
    assert len(res["tracked_titles_sha256"]) == 64
    assert len(res["calendar_sha256"]) == 64
    assert res["title_tick_count"][TITLE_A] == 2
    assert res["title_inversion_share"][TITLE_A] == pytest.approx(0.5)
