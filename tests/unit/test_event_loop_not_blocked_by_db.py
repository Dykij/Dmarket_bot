"""Обслуживание базы и чтения оценки кандидата не должны останавливать event loop.

Прямой синхронный вызов price_db из корутины ждёт _db_lock вместе со всем циклом, поэтому:
1) долгие операции обслуживания отпускают блокировку между порциями;
2) чтения истории в оценке кандидата идут через run_in_thread.
"""

import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import src.core.target_sniping.filter as filter_mod
import src.core.target_sniping.scheduler as sch
from src.core.target_sniping.underpriced import is_dmarket_underpriced
from src.db.price_history import PriceHistoryDB

HOLD_S = 0.4
MAX_STALL_S = 0.2


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    d = PriceHistoryDB()
    yield d
    d.state_conn.close()
    d.history_conn.close()


def _add_prices(db, n, age_days):
    ts = time.time() - age_days * 86400
    with db.history_conn:
        db.history_conn.executemany(
            "INSERT INTO price_history (hash_name, price, source, recorded_at) VALUES (?,?,?,?)",
            [("T", 1.0, "dmarket", ts)] * n,
        )


def _count(db, table="price_history"):
    return db.history_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


async def _longest_stall(coro):
    """Самая долгая пауза event loop за время работы coro."""
    longest, stop = 0.0, False

    async def ticker():
        nonlocal longest
        last = time.perf_counter()
        while not stop:
            await asyncio.sleep(0.005)
            now = time.perf_counter()
            longest = max(longest, now - last)
            last = now

    t = asyncio.create_task(ticker())
    await asyncio.sleep(0.02)
    try:
        result = await coro
    finally:
        stop = True
        await t
    return longest, result


class _BusyDb:
    """Держит _db_lock в другом потоке HOLD_S секунд, как это делает обслуживание базы."""

    def __init__(self, db):
        self._db, self._held = db, threading.Event()

    def __enter__(self):
        def hold():
            with self._db._db_lock:
                self._held.set()
                time.sleep(HOLD_S)

        self._t = threading.Thread(target=hold)
        self._t.start()
        assert self._held.wait(2)

    def __exit__(self, *exc):
        self._t.join()


def test_cleanup_deletes_at_most_max_rows_and_only_old(db):
    _add_prices(db, 25, age_days=40)
    _add_prices(db, 5, age_days=1)
    assert db.cleanup_old_prices(days=30, max_rows=10) == 10
    assert _count(db) == 20
    assert db.cleanup_old_prices(days=30) == 15
    assert _count(db) == 5


def test_cleanup_old_trades_honours_max_rows(db):
    old = time.time() - 100 * 86400
    with db.history_conn:
        db.history_conn.executemany(
            "INSERT INTO trade_history (hash_name, price, trade_date, recorded_at) VALUES (?,?,?,?)",
            [("T", 1.0, str(i), old) for i in range(7)],
        )
    assert db.cleanup_old_trades(days=90, max_rows=5) == 5
    assert db.cleanup_old_trades(days=90) == 2
    assert _count(db, "trade_history") == 0


@pytest.mark.asyncio
async def test_prune_removes_everything_in_separate_lock_holds(db, monkeypatch):
    monkeypatch.setattr(sch, "_PRUNE_BATCH_ROWS", 10)
    _add_prices(db, 35, age_days=40)
    _add_prices(db, 3, age_days=1)
    holds = []
    orig = db._run_locked
    monkeypatch.setattr(
        db, "_run_locked", lambda fn, *a, **k: (holds.append(1), orig(fn, *a, **k))[1]
    )
    assert await sch._prune_in_batches(db, db.cleanup_old_prices, days=30) == 35
    assert _count(db) == 3
    assert len(holds) == 4


def test_optimize_limits_analyze(db):
    db.optimize()
    for conn in (db.state_conn, db.history_conn):
        assert 0 < conn.execute("PRAGMA analysis_limit").fetchone()[0] <= 1000


@pytest.mark.asyncio
async def test_underpriced_check_waits_off_the_loop(db, monkeypatch):
    import src.db.price_history as ph

    monkeypatch.setattr(ph, "price_db", db)
    client = SimpleNamespace(get_last_sales=AsyncMock(return_value=[]))
    with _BusyDb(db):
        stall, res = await _longest_stall(is_dmarket_underpriced(client, "a8db", "T", 1.0))
    assert res["underpriced"] is False
    client.get_last_sales.assert_awaited_once()
    assert stall < MAX_STALL_S


@pytest.mark.asyncio
async def test_market_risk_reads_wait_off_the_loop(db, monkeypatch):
    """Кандидат доходит до чтений рисков; база занята именно в этот момент."""
    monkeypatch.setattr(filter_mod, "price_db", db)
    seen = []
    busy = _BusyDb(db)

    class Sniper(filter_mod._FilterMixin):
        _cur_cycle = 1

        async def _extract_and_validate_base_data(self, item):
            return "T", "id1", 500, 5.0

        def _passes_hard_filters(self, **k):
            return True

        async def _calculate_position_sizing(self, **k):
            return True

        def _check_advanced_market_risks(self, title, history, prices):
            seen.append(threading.current_thread() is threading.main_thread())
            return True  # кандидат отклонён: дальше идти незачем

    def pipeline(**k):
        busy.__enter__()
        return SimpleNamespace(passed=True, vwap_signal=0, cvd=0, vpin=0, trade_records=[])

    monkeypatch.setattr(filter_mod, "run_microstructure_pipeline", pipeline)
    s = Sniper()
    s.liquidity = SimpleNamespace(can_spend=lambda *a: True)
    try:
        stall, res = await _longest_stall(
            s._evaluate_candidate(
                item={},
                game_id="a8db",
                agg_prices={"T": {"best_ask": 5.0, "best_bid": 4.9, "ask_count": 50, "bid_count": 50}},
                current_balance=100.0,
                current_margin=0.1,
            )
        )
    finally:
        busy.__exit__()
    assert res is None
    assert seen == [False]
    assert stall < MAX_STALL_S
