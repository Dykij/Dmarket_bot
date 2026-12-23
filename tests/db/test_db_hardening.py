"""Hardening of the SQLite layer: no data loss at start-up, atomic migrations,
recorded schema versions, a consistent backup taken before a migration, and
writes that stay whole under threads.

Each test runs on temporary files (DMARKET_DATA_DIR is a temp dir), no network.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from src.db.price_history.core import PriceHistoryDB


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DMARKET_DATA_DIR", str(tmp_path))
    return tmp_path


def _legacy_state(path: Path) -> None:
    """State DB as written by an old bot: no migrated columns, no schema_version rows."""
    with sqlite3.connect(path) as old:
        old.execute(
            "CREATE TABLE virtual_inventory (id INTEGER PRIMARY KEY AUTOINCREMENT, hash_name TEXT NOT NULL,"
            " buy_price REAL NOT NULL, sell_price REAL, fee_paid REAL, profit REAL,"
            " status TEXT NOT NULL DEFAULT 'idle', acquired_at REAL NOT NULL, sold_at REAL)"
        )
        old.execute("INSERT INTO virtual_inventory (hash_name, buy_price, acquired_at) VALUES ('AK', 12.5, 1.0)")
    old.close()


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def test_startup_never_deletes_duplicate_trades(data_dir: Path) -> None:
    """Old duplicate trade rows stay in the table: the bot must not delete history on start."""
    db = PriceHistoryDB()
    db.history_conn.execute("DROP INDEX idx_trade_unique")
    for price in (10.0, 10.0, 11.0):
        db.history_conn.execute(
            "INSERT INTO trade_history (hash_name, price, trade_date, recorded_at) VALUES ('AK', ?, 'd1', 1.0)",
            (price,),
        )
    db.history_conn.commit()
    db.close()

    again = PriceHistoryDB()
    try:
        count = again.history_conn.execute("SELECT COUNT(*) FROM trade_history").fetchone()[0]
        assert count == 3
    finally:
        again.close()


def test_trade_batch_still_saves_when_duplicates_block_the_unique_index(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.history_conn.execute("DROP INDEX idx_trade_unique")
    db.history_conn.execute(
        "INSERT INTO trade_history (hash_name, price, trade_date, recorded_at) VALUES ('AK', 10.0, 'd1', 1.0)"
    )
    db.history_conn.execute(
        "INSERT INTO trade_history (hash_name, price, trade_date, recorded_at) VALUES ('AK', 10.0, 'd1', 1.0)"
    )
    db.history_conn.commit()
    db.close()

    again = PriceHistoryDB()
    try:
        again.save_trades_batch("AK", [{"price": 10.0, "date": "d1", "side": 1}, {"price": 12.0, "date": "d2"}])
        rows = again.history_conn.execute("SELECT price FROM trade_history ORDER BY price").fetchall()
        assert [r[0] for r in rows] == [10.0, 10.0, 12.0]
    finally:
        again.close()


def test_schema_versions_are_recorded_and_not_repeated(data_dir: Path) -> None:
    db = PriceHistoryDB()
    first = db.state_conn.execute("SELECT version FROM schema_version ORDER BY version").fetchall()
    db.close()
    again = PriceHistoryDB()
    try:
        second = again.state_conn.execute("SELECT version FROM schema_version ORDER BY version").fetchall()
    finally:
        again.close()
    assert first and [r[0] for r in first] == [r[0] for r in second]


def test_failed_migration_rolls_back_and_leaves_old_schema(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A crash in the middle of a migration must not leave half of it on disk."""
    _legacy_state(data_dir / "dmarket_state.db")
    before = _columns(sqlite3.connect(data_dir / "dmarket_state.db"), "virtual_inventory")

    calls = {"n": 0}
    real = PriceHistoryDB._safe_alter_add_column

    def fail_second(self, sql: str) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated crash mid-migration")
        real(self, sql)

    monkeypatch.setattr(PriceHistoryDB, "_safe_alter_add_column", fail_second)
    with pytest.raises(RuntimeError):
        PriceHistoryDB()

    monkeypatch.setattr(PriceHistoryDB, "_safe_alter_add_column", real)
    check = sqlite3.connect(data_dir / "dmarket_state.db")
    try:
        assert _columns(check, "virtual_inventory") == before
        assert check.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0] == 1
    finally:
        check.close()

    db = PriceHistoryDB()  # the next start completes the migration
    try:
        assert "exclusive" in _columns(db.state_conn, "virtual_inventory")
    finally:
        db.close()


def test_pre_migration_backup_holds_the_old_rows(data_dir: Path) -> None:
    _legacy_state(data_dir / "dmarket_state.db")
    db = PriceHistoryDB()
    try:
        backups = sorted((data_dir / "backups").glob("dmarket_state-pre-migration-*.db"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as b:
            assert b.execute("SELECT hash_name, buy_price FROM virtual_inventory").fetchall() == [("AK", 12.5)]
            assert "exclusive" not in _columns(b, "virtual_inventory")
    finally:
        db.close()

    again = PriceHistoryDB()  # already migrated: no new pre-migration copy
    try:
        assert len(sorted((data_dir / "backups").glob("dmarket_state-pre-migration-*.db"))) == 1
    finally:
        again.close()


def test_close_is_idempotent(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.close()
    db.close()


def test_concurrent_threads_lose_no_virtual_items(data_dir: Path) -> None:
    db = PriceHistoryDB()
    try:
        def worker(n: int) -> None:
            for i in range(25):
                db.add_virtual_item(f"item-{n}-{i}", 1.0)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        count = db.state_conn.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0]
        assert count == 6 * 25
    finally:
        db.close()


def test_profit_tracker_threads_lose_no_buys(data_dir: Path) -> None:
    """ProfitTrackerDB is called from asyncio.to_thread workers: concurrent buys must all land."""
    from src.db.profit_tracker import ProfitTrackerDB

    tracker = ProfitTrackerDB("ptest.db")
    try:
        def worker(n: int) -> None:
            for i in range(20):
                tracker.record_buy(f"item-{n}-{i}", 1.0, offer_id=f"o-{n}-{i}")

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        count = tracker.conn.execute("SELECT COUNT(*) FROM open_positions").fetchone()[0]
        assert count == 6 * 20
    finally:
        tracker.close()


def test_db_backup_writes_two_verified_copies_and_rotates(data_dir: Path) -> None:
    from src.db import backup as backup_mod

    db = PriceHistoryDB()
    try:
        db.add_virtual_item("AK", 1.0)
        dest = data_dir / "bk"
        for _ in range(3):
            paths = db.backup(dest_dir=dest, state_keep=2, history_keep=2, min_age_hours=0)
        assert len(paths) == 2
        for p in paths:
            backup_mod.verify(p)
        assert len(list(dest.glob("dmarket_state-daily-*.db"))) == 2
        with sqlite3.connect(sorted(dest.glob("dmarket_state-daily-*.db"))[-1]) as c:
            assert c.execute("SELECT COUNT(*) FROM virtual_inventory").fetchone()[0] == 1
    finally:
        db.close()


def test_version_2_database_gets_the_simulated_column_after_a_copy(data_dir: Path) -> None:
    db = PriceHistoryDB()
    db.add_virtual_item("Old", 5.0)
    with db.state_conn:
        db.state_conn.execute("ALTER TABLE virtual_inventory DROP COLUMN simulated")
        db.state_conn.execute("DELETE FROM schema_version WHERE version > 2")
    db.close()

    again = PriceHistoryDB()
    try:
        rows = again.state_conn.execute("SELECT hash_name, simulated FROM virtual_inventory").fetchall()
        assert [tuple(r) for r in rows] == [("Old", 0)]
    finally:
        again.close()
    assert len(list(data_dir.rglob("dmarket_state-pre-migration-*.db"))) == 1
