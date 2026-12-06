"""O5 v2 (2026-12-06): профиль конфигурации «как на Deck» в обвязке бэктеста.

backtest.engine импортируется внутри тестов: импорт на уровне модуля привязывает
Config модулей target_sniping до reset_config() в tests/conftest.py (см. test_fast_sleep.py).
"""

from __future__ import annotations

import csv
import gzip
import importlib
import json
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

WARMUP_END = 1792673400
TITLE_A = "AK-47 | Slate (Minimal Wear)"
DECK = {"MIN_SPREAD_PCT": 1.5, "MAX_SAME_ITEM_HOLDINGS": 2, "PRICE_RANGE_SCAN_ENABLED": False}
EXTRA_MODULES = (
    "src.core.target_sniping.core",
    "src.core.target_sniping.demand_strategy",
    "src.core.target_sniping.resale_pricing",
    "src.strategies.base",
)


def _clean_db() -> None:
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


@pytest.fixture(autouse=True)
def _isolated_state() -> Any:
    """Чистая БД и те же базовые настройки, что в test_backtest_v2.py; восстановление после теста."""
    _clean_db()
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
    cfg = cfg_mod.Config
    saved = {k: getattr(cfg, k) for k in overrides}
    for k, v in overrides.items():
        setattr(cfg, k, v)
    try:
        yield
    finally:
        for k, v in saved.items():
            setattr(cfg, k, v)


def _quote(title: str, ask: float, bid: float, created_at: int) -> TickQuote:
    return TickQuote(
        title=title,
        best_ask=ask,
        best_bid=bid,
        ask_count=10,
        bid_count=200,
        offer_id=f"{title}#1",
        created_at=created_at,
    )


def _write_snap_gz(path: Path, rows: list[tuple[int, str, float, float, int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["tick_ts", "recv_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"])
        for tick_ts, name, ask, bid, ask_cnt, bid_cnt in rows:
            writer.writerow([tick_ts, f"{tick_ts}.001", name, ask, bid, ask_cnt, bid_cnt])


def test_deck_profile_values_pinned() -> None:
    """Значения профиля совпадают с O5 v2 и покрывают ровно белый список."""
    from backtest.engine import ALLOWED_CONFIG_OVERRIDES, DECK_PROFILE_2026_12_06, DECK_PROFILE_NAME

    assert DECK_PROFILE_NAME == "DECK_2026_12_06"
    assert DECK_PROFILE_2026_12_06 == DECK
    assert set(DECK_PROFILE_2026_12_06) == set(ALLOWED_CONFIG_OVERRIDES)


def test_overrides_reach_all_config_modules_and_restore(monkeypatch: pytest.MonkeyPatch) -> None:
    """Переопределения доходят до Config всех модулей, читающих поля профиля, даже если
    модуль держит отдельный объект (как после reset_config); после восстановления — исходные значения."""
    from backtest import engine

    mods = [importlib.import_module(name) for name in EXTRA_MODULES]
    for mod in (mods[1], mods[3]):
        monkeypatch.setattr(mod, "Config", mod.Config.model_copy())

    targets = engine._config_targets()
    target_ids = {id(t) for t in targets}
    for mod in mods:
        assert id(mod.Config) in target_ids, mod.__name__

    before = [(t, {k: getattr(t, k) for k in DECK}) for t in targets]
    snaps = engine._snapshot_config_attrs()
    try:
        engine.apply_backtest_config(
            engine.BacktestConfig(config_overrides=dict(DECK), tracked_titles=[TITLE_A])
        )
        for t in targets:
            for key, val in DECK.items():
                assert getattr(t, key) == val
    finally:
        engine._restore_config_attrs(snaps)
    for t, vals in before:
        for key, val in vals.items():
            assert getattr(t, key) == val


@pytest.mark.parametrize(
    "overrides",
    [
        {"DRY_RUN": False},
        {"NOT_A_FIELD": 1},
        {"MIN_SPREAD_PCT": "1.5"},
        {"PRICE_RANGE_SCAN_ENABLED": 0},
        {"MAX_SAME_ITEM_HOLDINGS": True},
    ],
)
def test_invalid_overrides_rejected_before_any_change(overrides: dict[str, Any]) -> None:
    """Неизвестный ключ или неверный тип → ValueError до любых изменений Config."""
    from backtest import engine

    targets = engine._config_targets()
    before = [(t, (t.DRY_RUN, t.MIN_SPREAD_PCT, t.TRADE_LOCK_HOURS)) for t in targets]
    with pytest.raises(ValueError):
        engine.apply_backtest_config(
            engine.BacktestConfig(config_overrides=overrides, tracked_titles=[TITLE_A])
        )
    for t, vals in before:
        assert (t.DRY_RUN, t.MIN_SPREAD_PCT, t.TRADE_LOCK_HOURS) == vals


@pytest.mark.asyncio
async def test_run_backtest_records_overrides_and_restores() -> None:
    """run_backtest пишет config_overrides и applied_config и восстанавливает Config после прогона."""
    from backtest import engine

    orig = {k: getattr(cfg_mod.Config, k) for k in DECK}
    t0 = WARMUP_END + 300
    timeline = [(t0, {TITLE_A: _quote(TITLE_A, 1.00, 1.15, t0)})]
    res = await engine.run_backtest(
        timeline,
        engine.BacktestConfig(
            start_balance_usd=1000.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=[TITLE_A],
            config_overrides=dict(DECK),
        ),
    )
    assert res["config_overrides"] == DECK
    applied = res["applied_config"]
    assert applied["MIN_SPREAD_PCT"] == 1.5
    assert applied["MAX_SAME_ITEM_HOLDINGS"] == 2
    assert applied["PRICE_RANGE_SCAN_ENABLED"] is False
    for key, val in orig.items():
        assert getattr(cfg_mod.Config, key) == val


@pytest.mark.asyncio
async def test_min_spread_profile_changes_buy_threshold() -> None:
    """MIN_SPREAD_PCT 1.5 против 6.0 на одной синтетике (инверсия 4–20%): с 1.5 покупается
    строго больше названий, и всё купленное при 6.0 покупается и при 1.5."""
    from backtest import engine

    t0 = WARMUP_END + 300
    ks = list(range(4, 21))
    titles = [f"Synthetic Item {k:02d} (Field-Tested)" for k in ks]
    quotes = {t: _quote(t, 1.00, round(1.00 + k / 100.0, 2), t0) for t, k in zip(titles, ks)}
    timeline = [(t0, quotes)]
    common = {"MAX_SAME_ITEM_HOLDINGS": 2, "PRICE_RANGE_SCAN_ENABLED": False}

    def _cfg(min_spread: float) -> Any:
        return engine.BacktestConfig(
            start_balance_usd=1000.0,
            warmup_end_ts=WARMUP_END,
            tracked_titles=titles,
            config_overrides={**common, "MIN_SPREAD_PCT": min_spread},
        )

    res_default = await engine.run_backtest(timeline, _cfg(6.0))
    _clean_db()
    res_deck = await engine.run_backtest(timeline, _cfg(1.5))

    def _inv(res: dict[str, Any]) -> list[float]:
        return sorted(round(b["bid"] / b["ask"] - 1.0, 4) for b in res["buy_trades"])

    inv_default, inv_deck = _inv(res_default), _inv(res_deck)
    print(
        f"PROFILE_EFFECT default_buys={len(inv_default)} deck_buys={len(inv_deck)} "
        f"default_min_inv={inv_default[0] if inv_default else None} "
        f"deck_min_inv={inv_deck[0] if inv_deck else None}"
    )
    bought_default = {b["title"] for b in res_default["buy_trades"]}
    bought_deck = {b["title"] for b in res_deck["buy_trades"]}
    assert bought_default <= bought_deck
    assert len(inv_deck) > len(inv_default)


def test_run_one_applies_deck_profile(tmp_path: Path) -> None:
    """Изолированный run_one всегда применяет профиль DECK_2026_12_06 и пишет его в результат."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    t0 = WARMUP_END + 300
    snaps_dir = tmp_path / "snaps"
    _write_snap_gz(
        snaps_dir / f"snap_run{DEFAULT_MIN_RUN_ID}-a1.csv.gz",
        [(t0, TITLE_A, 1.00, 1.15, 10, 200)],
    )
    titles_json = tmp_path / "titles.json"
    titles_json.write_text(json.dumps([TITLE_A]), encoding="utf-8")
    work_dir = tmp_path / "work"
    data_dir = work_dir / "sub_data"
    data_dir.mkdir(parents=True)
    out_json = tmp_path / "out.json"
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
        env=build_isolated_env(work_dir=work_dir, data_dir=data_dir, mode="M0"),
    )
    res = json.loads(out_json.read_text(encoding="utf-8"))
    assert res["config_profile"] == "DECK_2026_12_06"
    assert res["config_overrides"] == DECK
    assert res["applied_config"]["MIN_SPREAD_PCT"] == 1.5
    assert res["applied_config"]["MAX_SAME_ITEM_HOLDINGS"] == 2
    assert res["applied_config"]["PRICE_RANGE_SCAN_ENABLED"] is False
