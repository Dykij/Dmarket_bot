"""Audit 2026-12-13 (E2/E3): trade window = most recent trades by trade time, oldest first;
true aggressor side from last-sales txOperationType is kept and used by CVD/VPIN."""

from __future__ import annotations

import sqlite3
import time
from unittest.mock import AsyncMock

import pytest

from src.analysis.microstructure import compute_cvd, compute_vpin
from src.api.dmarket_api_client import DMarketAPIClient
from src.db.price_history.core import PriceHistoryDB


@pytest.fixture()
def db(tmp_path):
    instance = PriceHistoryDB(
        state_db=str(tmp_path / "state.db"), history_db=str(tmp_path / "history.db")
    )
    yield instance
    instance.close()


def _sale(price: float, ts: int, side: int | None = None) -> dict:
    return {"price": price, "date": str(ts), "timestamp": float(ts), "side": side}


def test_window_is_latest_trades_by_trade_time_oldest_first(db: PriceHistoryDB) -> None:
    now = int(time.time())
    # newer batch inserted first, older batch inserted second (insert order != trade order)
    db.save_trades_batch("T", [_sale(13.0, now - 100), _sale(14.0, now - 50)])
    db.save_trades_batch("T", [_sale(11.0, now - 400), _sale(12.0, now - 300)])
    out = db.get_trade_history("T", days=30, limit=3)
    assert [r["price"] for r in out] == [12.0, 13.0, 14.0]
    assert [r["timestamp"] for r in out] == [now - 300, now - 100, now - 50]


def test_window_respects_trade_time_cutoff(db: PriceHistoryDB) -> None:
    now = int(time.time())
    db.save_trades_batch("T", [_sale(9.0, now - 40 * 86400), _sale(10.0, now - 60)])
    assert [r["price"] for r in db.get_trade_history("T", days=30, limit=200)] == [10.0]


def test_side_is_stored_and_read(db: PriceHistoryDB) -> None:
    now = int(time.time())
    db.save_trades_batch("T", [_sale(10.0, now - 20, 1), _sale(10.5, now - 10, -1), _sale(11.0, now - 5)])
    assert [r["side"] for r in db.get_trade_history("T")] == [1, -1, None]


def test_same_sales_saved_twice_are_not_duplicated(db: PriceHistoryDB) -> None:
    now = int(time.time())
    batch = [_sale(10.0, now - 20, 1), _sale(10.5, now - 10, -1)]
    db.save_trades_batch("T", batch)
    db.save_trades_batch("T", batch)
    assert len(db.get_trade_history("T")) == 2


def test_non_numeric_trade_date_falls_back_to_insert_time(db: PriceHistoryDB) -> None:
    db.save_trades_batch("T", [{"price": 11.5, "date": "2026-10-01"}])
    out = db.get_trade_history("T", days=30, limit=10)
    assert [r["price"] for r in out] == [11.5]
    assert out[0]["timestamp"] == pytest.approx(time.time(), abs=60)


def test_existing_db_without_side_column_is_migrated(tmp_path) -> None:
    hist = tmp_path / "history.db"
    conn = sqlite3.connect(hist)
    conn.execute(
        "CREATE TABLE trade_history (id INTEGER PRIMARY KEY AUTOINCREMENT, hash_name TEXT NOT NULL, "
        "price REAL NOT NULL, trade_date TEXT, recorded_at REAL NOT NULL, "
        "source TEXT NOT NULL DEFAULT 'dmarket_last_sales')"
    )
    conn.execute(
        "INSERT INTO trade_history (hash_name, price, trade_date, recorded_at) VALUES ('T', 10.0, ?, ?)",
        (str(int(time.time()) - 10), time.time()),
    )
    conn.commit()
    conn.close()
    inst = PriceHistoryDB(state_db=str(tmp_path / "state.db"), history_db=str(hist))
    try:
        assert inst.get_trade_history("T") == [
            {"price": 10.0, "timestamp": pytest.approx(time.time() - 10, abs=5), "side": None}
        ]
    finally:
        inst.close()


@pytest.mark.asyncio
async def test_last_sales_keeps_side_and_timestamp() -> None:
    client = DMarketAPIClient("key", "sec")
    client.make_request = AsyncMock(return_value={"sales": [
        {"price": "10.00", "date": "1795258947", "txOperationType": "Offer"},
        {"price": "9.50", "date": "1795258000", "txOperationType": "Target"},
        {"price": "9.70", "date": "x"},
    ]})
    out = await client.get_last_sales("a8db", "T")
    assert [(s["side"], s["timestamp"]) for s in out] == [
        (1, 1795258947.0), (-1, 1795258000.0), (None, None)
    ]


def test_cvd_uses_true_side_over_price_heuristic() -> None:
    # every trade prints BELOW the running mid (heuristic says sell) but all are buyer-initiated
    sales = [{"price": p, "side": 1} for p in (10.0, 9.9, 9.8, 9.7, 9.6)]
    # all 5 counted as buys (the heuristic would give -4: first trade has no mid, the rest are below it)
    assert compute_cvd(sales) == 5.0


def test_cvd_heuristic_still_used_when_side_unknown() -> None:
    sales = [{"price": p} for p in (10.0, 9.9, 9.8, 9.7, 9.6)]
    assert compute_cvd(sales) == -4.0


def test_vpin_one_sided_flow_is_maximal() -> None:
    sales = [{"price": 10.0 + (i % 2) * 0.1, "side": 1} for i in range(32)]
    assert compute_vpin(sales, n_buckets=8) == pytest.approx(1.0)


def test_side_is_filled_when_the_same_sale_is_seen_again(db: PriceHistoryDB) -> None:
    now = int(time.time())
    db.save_trades_batch("T", [_sale(10.0, now - 20)])  # saved before sides were known
    db.save_trades_batch("T", [_sale(10.0, now - 20, -1)])
    assert [(r["price"], r["side"]) for r in db.get_trade_history("T")] == [(10.0, -1)]
