"""Concurrency race and deadlock regression tests for PriceHistoryDB.get_recent_prices."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from src.db.price_history.core import PriceHistoryDB
from src.utils import clock

TITLE = "AK-47 | Redline (Field-Tested)"
EXPECTED_ROWS = 50


@pytest.mark.asyncio
async def test_concurrent_get_recent_prices_no_race_or_corruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduces bot race: default executor + run_in_thread + sync calls on history_conn."""
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    db = PriceHistoryDB()
    try:
        base_ts = 1_790_000_000.0
        with clock.frozen(base_ts):
            db.record_prices_batch(
                [(TITLE, 10.0 + i * 0.01, "dmarket") for i in range(EXPECTED_ROWS)]
            )
            db.save_trades_batch(
                TITLE,
                [{"price": 10.0 + i * 0.05, "date": f"2026-10-{1 + (i % 9):02d}"} for i in range(10)],
            )

            sem = asyncio.Semaphore(10)
            errors: list[str] = []
            bad_lengths: list[int] = []
            loop = asyncio.get_running_loop()

            async def _worker(worker_id: int) -> None:
                for step in range(300):
                    async with sem:
                        try:
                            mod = step % 5
                            if mod == 0:
                                rows = await loop.run_in_executor(
                                    None, db.get_recent_prices, TITLE, 14
                                )
                                if len(rows) != EXPECTED_ROWS:
                                    bad_lengths.append(len(rows))
                            elif mod == 1:
                                rows = await db.run_in_thread(
                                    db.get_recent_prices, TITLE, 7
                                )
                                if len(rows) != EXPECTED_ROWS:
                                    bad_lengths.append(len(rows))
                            elif mod == 2:
                                rows = db.get_recent_prices(TITLE, days=3)
                                if len(rows) != EXPECTED_ROWS:
                                    bad_lengths.append(len(rows))
                            elif mod == 3:
                                avg = db.get_avg_price(TITLE, days=14)
                                if avg is None or avg <= 0:
                                    bad_lengths.append(-1)
                            else:
                                trades = db.get_trade_history(TITLE, days=30, limit=200)
                                if len(trades) != 10:
                                    bad_lengths.append(len(trades))
                        except Exception as exc:  # noqa: BLE001
                            errors.append(f"w{worker_id}#{step}: {type(exc).__name__}: {exc}")

            await asyncio.gather(*[_worker(i) for i in range(10)])

        assert errors == [], f"Unexpected concurrency errors (count={len(errors)}): {errors[:5]}"
        assert bad_lengths == [], f"Corrupted row counts (count={len(bad_lengths)}): {bad_lengths[:10]}"
    finally:
        db.state_conn.close()
        db.history_conn.close()


@pytest.mark.asyncio
async def test_run_in_thread_get_recent_prices_no_deadlock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Calling history reads (and nested callers) via run_in_thread must not deadlock."""
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    db = PriceHistoryDB()
    try:
        base_ts = 1_790_000_000.0
        with clock.frozen(base_ts):
            db.record_prices_batch([(TITLE, 12.0 - i * 0.1, "dmarket") for i in range(5)])
            db.save_trades_batch(TITLE, [{"price": 11.5, "date": "2026-10-01"}])
            rows = await asyncio.wait_for(
                db.run_in_thread(db.get_recent_prices, TITLE, 7),
                timeout=2.0,
            )
            crashing = await asyncio.wait_for(
                db.run_in_thread(db.is_crashing, TITLE, 3),
                timeout=2.0,
            )
            not_wash = await asyncio.wait_for(
                db.run_in_thread(db.detect_wash_trading, TITLE, 14),
                timeout=2.0,
            )
            trades = await asyncio.wait_for(
                db.run_in_thread(db.get_trade_history, TITLE, 30, 200),
                timeout=2.0,
            )
            direct_rows = db.get_recent_prices(TITLE, days=7)
            assert len(rows) == 5
            assert len(direct_rows) == 5
            assert isinstance(crashing, bool)
            assert isinstance(not_wash, bool)
            assert len(trades) == 1
    finally:
        db.state_conn.close()
        db.history_conn.close()
