"""Shared helpers of the test_backtest_v2 family of tests."""

from __future__ import annotations

import csv
import gzip
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import src.config as cfg_mod
from backtest.fake_client import TickQuote
from backtest.run_one import build_isolated_env
from backtest.snapshots import DEFAULT_MIN_RUN_ID
from src.db.price_history import price_db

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


@pytest.fixture()
def _disable_capital_velocity() -> Any:
    """Disable CAPITAL_VELOCITY_ENABLED for tests isolating episode/saturation gates; restored after test."""
    orig = cfg_mod.Config.CAPITAL_VELOCITY_ENABLED
    cfg_mod.Config.CAPITAL_VELOCITY_ENABLED = False
    try:
        yield
    finally:
        cfg_mod.Config.CAPITAL_VELOCITY_ENABLED = orig


def _set_cfg(monkeypatch: pytest.MonkeyPatch, **values: Any) -> None:
    """Set Config attrs on src.config and cycle_orchestrator instances (independent of .env)."""
    from src.core.target_sniping import cycle_orchestrator as orch_mod

    targets = {id(cfg_mod.Config): cfg_mod.Config, id(orch_mod.Config): orch_mod.Config}
    for cfg in targets.values():
        for key, val in values.items():
            monkeypatch.setattr(cfg, key, val)
