"""Synthetic benchmark for backtest v2 (manual script, not a test).

Generates 300 titles x 120 ticks (60 warmup + 60 trading, with some inverted
quotes) and runs ``backtest/run_one.py`` in isolated subprocesses to measure
warmup vs trading sec/tick, peak RSS, and extrapolated 8-run matrix duration.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from backtest.engine import load_titles_v1
from backtest.snapshots import DEFAULT_MIN_RUN_ID, DEFAULT_WINDOW_START_TS

WARMUP_TICKS = 60
TRADING_TICKS = 60
TOTAL_TICKS = WARMUP_TICKS + TRADING_TICKS
STEP_SECONDS = 300
REAL_WARMUP_TICKS = 4032
REAL_TRADING_TICKS = 8065
MATRIX_RUNS = 8


def _write_synthetic_dataset(
    out_dir: Path,
    titles: list[str],
    num_ticks: int,
    start_ts: int,
    warmup_ticks: int,
) -> None:
    snap_buf = io.StringIO()
    snap_writer = csv.writer(snap_buf)
    snap_writer.writerow(
        ["tick_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"]
    )

    ticks_buf = io.StringIO()
    ticks_writer = csv.writer(ticks_buf)
    ticks_writer.writerow(["tick_ts", "status"])

    for idx in range(num_ticks):
        tick_ts = start_ts + idx * STEP_SECONDS
        ticks_writer.writerow([tick_ts, "ok"])
        is_trading = idx >= warmup_ticks
        for t_idx, title in enumerate(titles):
            if is_trading and t_idx < 10 and idx in (warmup_ticks + 5, warmup_ticks + 15):
                best_ask = 5.00
                best_bid = 7.00
            else:
                best_ask = 6.00 + (t_idx % 5) * 0.10
                best_bid = 5.50 + (t_idx % 5) * 0.10
            snap_writer.writerow([tick_ts, title, f"{best_ask:.2f}", f"{best_bid:.2f}", 5, 5])

    snap_path = out_dir / f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz"
    ticks_path = out_dir / f"ticks_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz"
    snap_path.write_bytes(gzip.compress(snap_buf.getvalue().encode("utf-8")))
    ticks_path.write_bytes(gzip.compress(ticks_buf.getvalue().encode("utf-8")))


def _run_one_subprocess(
    repo_root: Path,
    snapshots_dir: Path,
    output_json: Path,
    warmup_end_ts: int,
) -> float:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": str(repo_root),
        "PYTHONHASHSEED": "0",
        "TZ": "UTC",
        "DMARKET_DATA_DIR": str(output_json.parent / "data"),
    }
    cmd = [
        sys.executable,
        "-I",
        "-B",
        str(repo_root / "backtest" / "run_one.py"),
        "--snapshots-dir",
        str(snapshots_dir),
        "--output-json",
        str(output_json),
        "--mode",
        "M1",
        "--start-balance",
        "1000.0",
        "--min-run-id",
        str(DEFAULT_MIN_RUN_ID),
        "--warmup-end-ts",
        str(warmup_end_ts),
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=str(repo_root), env=env, capture_output=True, text=True)
    elapsed = time.perf_counter() - t0
    if proc.returncode != 0:
        raise RuntimeError(
            f"run_one.py failed (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
        )
    return elapsed


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    titles = load_titles_v1()
    if len(titles) != 300:
        raise RuntimeError(f"Expected 300 titles from titles_v1.txt, got {len(titles)}")

    warmup_end_ts = DEFAULT_WINDOW_START_TS + WARMUP_TICKS * STEP_SECONDS

    with tempfile.TemporaryDirectory(prefix="bt4_bench_") as tmp:
        tmp_path = Path(tmp)
        warmup_dir = tmp_path / "warmup_snaps"
        full_dir = tmp_path / "full_snaps"
        warmup_dir.mkdir()
        full_dir.mkdir()

        _write_synthetic_dataset(
            warmup_dir, titles, WARMUP_TICKS, DEFAULT_WINDOW_START_TS, WARMUP_TICKS
        )
        _write_synthetic_dataset(
            full_dir, titles, TOTAL_TICKS, DEFAULT_WINDOW_START_TS, WARMUP_TICKS
        )

        warmup_json = tmp_path / "warmup_out.json"
        full_json = tmp_path / "full_out.json"

        warmup_elapsed = _run_one_subprocess(repo_root, warmup_dir, warmup_json, warmup_end_ts)
        full_elapsed = _run_one_subprocess(repo_root, full_dir, full_json, warmup_end_ts)

        full_result = json.loads(full_json.read_text(encoding="utf-8"))
        buys = len(full_result.get("buy_trades", []))
        sleep_calls_total = int(full_result.get("sleep_calls_total", 0))

    peak_rss_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    peak_rss_mb = peak_rss_kb / 1024.0

    warmup_sec_per_tick = warmup_elapsed / WARMUP_TICKS
    trading_elapsed = max(0.0, full_elapsed - warmup_elapsed)
    trading_sec_per_tick = trading_elapsed / TRADING_TICKS
    overall_sec_per_tick = full_elapsed / TOTAL_TICKS

    est_matrix_sec = (
        warmup_sec_per_tick * REAL_WARMUP_TICKS + trading_sec_per_tick * REAL_TRADING_TICKS
    ) * MATRIX_RUNS
    est_matrix_hours = est_matrix_sec / 3600.0

    print(f"titles={len(titles)} warmup_ticks={WARMUP_TICKS} trading_ticks={TRADING_TICKS}")
    print(
        f"warmup_total_sec={warmup_elapsed:.4f} warmup_sec_per_tick={warmup_sec_per_tick:.6f}"
    )
    print(
        f"trading_total_sec={trading_elapsed:.4f} trading_sec_per_tick={trading_sec_per_tick:.6f}"
    )
    print(
        f"total_sec={full_elapsed:.4f} sec_per_tick={overall_sec_per_tick:.6f} "
        f"buy_trades={buys} sleep_calls_total={sleep_calls_total}"
    )
    print(f"peak_rss_kb={peak_rss_kb} peak_rss_mb={peak_rss_mb:.2f}")
    print(
        f"estimated_matrix_sec={est_matrix_sec:.2f} estimated_matrix_hours={est_matrix_hours:.2f} "
        f"((warmup_sec_per_tick * {REAL_WARMUP_TICKS} + trading_sec_per_tick * {REAL_TRADING_TICKS}) * {MATRIX_RUNS}; "
        f"оценка по синтетике)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
