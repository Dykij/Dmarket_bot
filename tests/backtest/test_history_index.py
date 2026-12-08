"""O6 (2026-12-07): backtest/history_index.py must answer exactly like SQLite.

backtest.engine is imported inside tests (module-level import binds Config of
target_sniping modules before reset_config() in tests/conftest.py).
"""

from __future__ import annotations

import json
import random
from typing import Any

import pytest

import src.config as cfg_mod
from backtest.fake_client import TickQuote
from backtest.history_index import HistoryIndex
from src.db.price_history import price_db
from src.utils import clock

WARMUP_END = 1792673400
SQL_GET = type(price_db).get_recent_prices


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
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone():
            conn.execute("DELETE FROM sqlite_sequence")  # AUTOINCREMENT ids restart for the 2nd run
        conn.commit()


@pytest.fixture(autouse=True)
def _isolated_state() -> Any:
    """Чистая БД, базовые настройки как в test_backtest_v2.py, часы и подмены восстанавливаются."""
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
        for name in ("record_prices_batch", "get_recent_prices", "cleanup_old_prices"):
            price_db.__dict__.pop(name, None)
        clock.clear()
        _clean_db()


def test_random_sequences_match_sql_including_ties() -> None:
    """Случайные записи/чтения (в т.ч. повторы названия в одной пачке = равные метки):
    ответ индекса совпадает с SQL по значениям, типам и порядку."""
    rng = random.Random(20261208)
    titles = [f"T{i}" for i in range(6)]
    idx = HistoryIndex(price_db)
    idx.install()
    t = 1_791_463_800.0
    checks = 0
    for step in range(400):
        clock.set_now(t)
        if rng.random() < 0.6:
            batch = [(rng.choice(titles), round(rng.uniform(-1.0, 50.0), 2), "dmarket") for _ in range(rng.randint(1, 8))]
            price_db.record_prices_batch(batch)
        for name in rng.sample(titles, 3):
            days = rng.choice([0.0035, 0.01, 0.5, 1, 2, 7, 14, 1.25])
            got = price_db.get_recent_prices(name, days=days)
            exp = SQL_GET(price_db, name, days=days)
            assert got == exp, (step, name, days)
            assert [tuple(map(type, r)) for r in got] == [tuple(map(type, r)) for r in exp]
            checks += 1
        t += rng.choice([0.0, 60.0, 300.0, 3600.0])
    assert checks == 1200
    assert idx.ties > 0  # duplicates in one batch were exercised
    idx.uninstall()
    assert "get_recent_prices" not in price_db.__dict__


def test_install_loads_existing_rows_and_cleanup_is_mirrored() -> None:
    """Строки, записанные до установки, видны; cleanup_old_prices удаляет и в SQLite, и в индексе."""
    clock.set_now(1_000_000.0)
    price_db.record_prices_batch([("A", 1.0, "dmarket"), ("B", 2.0, "dmarket")])
    clock.set_now(1_000_000.0 + 40 * 86400)
    price_db.record_prices_batch([("A", 3.0, "dmarket")])
    idx = HistoryIndex(price_db)
    idx.install()
    assert price_db.get_recent_prices("A", days=60) == SQL_GET(price_db, "A", days=60)
    assert len(price_db.get_recent_prices("A", days=60)) == 2
    deleted = price_db.cleanup_old_prices(days=30)
    assert deleted == 2
    for name in ("A", "B"):
        assert price_db.get_recent_prices(name, days=90) == SQL_GET(price_db, name, days=90)
    assert price_db.get_recent_prices("A", days=90) == [(3.0, 1_000_000.0 + 40 * 86400)]
    idx.uninstall()


def _quote(title: str, ask: float, bid: float, created_at: int) -> TickQuote:
    return TickQuote(
        title=title, best_ask=ask, best_bid=bid, ask_count=10, bid_count=200,
        offer_id=f"{title}#{created_at}", created_at=created_at,
    )


def _synthetic_m1_timeline() -> list[tuple[int, dict[str, TickQuote]]]:
    """6 названий, 240 тиков по 300 с (120 прогрева): два скачка >15% (детектор пампов),
    перевёрнутые стаканы на 20% в торговой части (покупки) и обычные стаканы (выходы по bid)."""
    rng = random.Random(7)
    titles = [f"Synthetic Index Item {i} (Field-Tested)" for i in range(6)]
    start = WARMUP_END - 120 * 300
    timeline = []
    level = {t: rng.uniform(1.0, 5.0) for t in titles}
    for k in range(240):
        ts = start + k * 300
        quotes = {}
        for i, t in enumerate(titles):
            if (i, k) in ((0, 60), (1, 150)):
                level[t] *= 1.25
            ask = round(level[t], 2)
            inverted = k >= 120 and (k + i) % 9 == 0
            bid = round(ask * (1.20 if inverted else 0.97), 2)
            quotes[t] = _quote(t, ask, bid, ts - (ts % 3600))
        timeline.append((ts, quotes))
    return timeline


@pytest.mark.asyncio
async def test_m1_run_json_identical_with_and_without_index() -> None:
    """Прогон M1 (запись истории включена) с индексом и без даёт одинаковый результат
    (кроме служебных полей history_index*)."""
    from backtest import engine

    timeline = _synthetic_m1_timeline()
    titles = sorted(timeline[0][1])

    def _cfg(flag: bool) -> Any:
        return engine.BacktestConfig(
            start_balance_usd=1000.0,
            warmup_end_ts=WARMUP_END,
            price_history_recording_enabled=True,
            mode="M1",
            tracked_titles=titles,
            trade_lock_hours=6,
            config_overrides=dict(engine.DECK_PROFILE_2026_12_06),
            history_index=flag,
        )

    async def _run(flag: bool) -> dict[str, Any]:
        tracker = engine.SleepTracker(fast_sleep=True, max_calls_per_tick=20_000)
        tracker.install()
        try:
            return await engine.run_backtest(timeline, _cfg(flag), sleep_tracker=tracker)
        finally:
            tracker.uninstall()

    res_off = await _run(False)
    rows_off = price_db.history_conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
    _clean_db()
    res_on = await _run(True)
    rows_on = price_db.history_conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]

    assert res_off["history_index"] is False and res_on["history_index"] is True
    assert res_on["history_index_ties"] == 0
    assert rows_off == rows_on > 0
    assert "get_recent_prices" not in price_db.__dict__  # uninstalled after the run

    def _norm(res: dict[str, Any]) -> str:
        d = {k: v for k, v in res.items() if not k.startswith("history_index")}
        return json.dumps(d, sort_keys=True, default=str)

    assert _norm(res_off) == _norm(res_on)
    assert res_on["buy_trades"], "synthetic must exercise buys"
