"""Databases written by older versions of the bot open without losing rows."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.db.price_history.core import PriceHistoryDB


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("src.db.price_history.core.get_data_dir", lambda: tmp_path)
    return tmp_path


def test_old_inventory_gets_the_new_columns(data_dir: Path) -> None:
    with sqlite3.connect(data_dir / "dmarket_state.db") as old:
        old.execute(
            "CREATE TABLE virtual_inventory (id INTEGER PRIMARY KEY AUTOINCREMENT, hash_name TEXT NOT NULL,"
            " buy_price REAL NOT NULL, sell_price REAL, fee_paid REAL, profit REAL,"
            " status TEXT NOT NULL DEFAULT 'idle', acquired_at REAL NOT NULL, sold_at REAL)"
        )
        old.execute("INSERT INTO virtual_inventory (hash_name, buy_price, acquired_at) VALUES ('AK', 12.5, 1.0)")
    old.close()
    db = PriceHistoryDB()
    try:
        (row,) = db.get_virtual_inventory(status="idle", only_unlocked=False)
        assert (row["hash_name"], row["buy_price"], row["exclusive"], row["unlock_at"]) == ("AK", 12.5, 0, 0)
        assert row["dm_item_id"] is None and row["dm_offer_id"] is None
        db.mark_listed(row["id"], "offer-1", 15.0)
        assert db.get_virtual_inventory(status="idle", only_unlocked=False) == []
    finally:
        db.close()


def test_second_start_changes_nothing(data_dir: Path) -> None:
    def schema(db: PriceHistoryDB) -> list[tuple]:
        q = "SELECT name, sql FROM sqlite_master ORDER BY name"
        return [tuple(r) for c in (db.state_conn, db.history_conn) for r in c.execute(q).fetchall()]

    first = PriceHistoryDB()
    before = schema(first)
    first.close()
    second = PriceHistoryDB()
    try:
        assert schema(second) == before
    finally:
        second.close()


def test_duplicate_trades_are_kept_not_deleted(data_dir: Path) -> None:
    """Old duplicate sales are history: start-up keeps every row (no DELETE on the live DB)."""
    db = PriceHistoryDB()
    db.history_conn.execute("DROP INDEX idx_trade_unique")
    for price, date in ((10.0, "d1"), (10.0, "d1"), (11.0, "d1")):
        db.history_conn.execute(
            "INSERT INTO trade_history (hash_name, price, trade_date, recorded_at) VALUES ('AK', ?, ?, 1.0)", (price, date)
        )
    db.history_conn.commit()
    db.close()
    again = PriceHistoryDB()
    try:
        rows = again.history_conn.execute("SELECT price FROM trade_history ORDER BY price").fetchall()
        assert [r["price"] for r in rows] == [10.0, 10.0, 11.0]
    finally:
        again.close()
