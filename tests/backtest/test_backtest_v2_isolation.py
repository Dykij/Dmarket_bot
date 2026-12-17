"""Backtest v2: isolated processes, files, network and events."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import src.config as cfg_mod
from backtest.fake_client import FakeDMarketClient
from backtest.run_one import build_isolated_env
from backtest.snapshots import DEFAULT_MIN_RUN_ID
from src.db.price_history import price_db
from tests.backtest._backtest_v2_helpers import (  # noqa: F401
    TITLE_A,
    WARMUP_END,
    _clean_price_db_tables,
    _quote,
    _run_bt,
    _run_one_subprocess,
    _write_snap_gz,
    _write_ticks_gz,
)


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


@pytest.mark.usefixtures("fee_5pct")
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


@pytest.mark.usefixtures("fee_5pct")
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
